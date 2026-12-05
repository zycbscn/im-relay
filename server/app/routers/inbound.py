from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import Client, InboundMessage, Media, new_id
from ..security import require_admin, require_agent
from ..services import taskbot
from ..services.delivery import enqueue
from ..ws_manager import manager

agent_router = APIRouter(prefix="/v1", dependencies=[Depends(require_agent)])
admin_router = APIRouter(prefix="/api", dependencies=[Depends(require_admin)])


class InboundIn(BaseModel):
    client_uid: str
    conversation_id: str
    conversation_type: str = "group"
    sender_id: str = ""
    sender_name: str = ""
    content: str = ""
    message_type: str = "text"
    message_id: str = ""
    is_at: bool = False
    at_list: list[str] = []
    is_self: bool = False


def _store_media(
    session: Session,
    client_uid: str,
    data: bytes,
    filename: str,
    kind: str = "image",
    content_type: str = "image/png",
) -> str:
    media_id = new_id("med")
    suffix = Path(filename).suffix or ".png"
    target = settings.media_dir / f"{media_id}{suffix}"
    target.write_bytes(data)
    session.add(
        Media(
            media_id=media_id,
            client_uid=client_uid,
            filename=filename,
            content_type=content_type,
            size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            kind=kind,
        )
    )
    return media_id


def _should_reply(client: Client | None, message: InboundIn) -> bool:
    if message.message_type != "text":
        return False
    if message.is_self:
        return False
    if not message.content.strip():
        return False
    if message.conversation_type == "group" and not message.is_at:
        return False
    return True


@agent_router.post("/inbound")
async def receive_inbound(payload: InboundIn, session: Session = Depends(get_db)) -> dict:
    record = InboundMessage(
        client_uid=payload.client_uid,
        conversation_id=payload.conversation_id,
        conversation_type=payload.conversation_type,
        sender_id=payload.sender_id,
        sender_name=payload.sender_name,
        content=payload.content,
        message_type=payload.message_type,
        message_id=payload.message_id,
        handled=0,
    )
    session.add(record)
    session.flush()

    client = session.get(Client, payload.client_uid)
    if not _should_reply(client, payload):
        return {"stored": True, "replied": False}

    from ..models import TeamBinding

    binding = session.get(TeamBinding, payload.conversation_id)
    team_code = binding.team_code if binding is not None else "default"

    result = await asyncio.to_thread(
        taskbot.handle_command, payload.content, payload.sender_name, team_code
    )
    record.command = result.command
    record.reply = result.reply
    record.error = result.error
    record.handled = 1 if result.ok else 0

    if not result.reply:
        return {"stored": True, "replied": False, "error": result.error}

    target = {
        "conversation_id": payload.conversation_id,
        "conversation_type": payload.conversation_type,
        "client_uid": payload.client_uid,
        "agent_id": client.agent_id if client else "",
        "client_id": client.client_id if client else "",
        "account_id": client.account_id if client else "",
    }
    if result.image:
        media_id = _store_media(
            session, payload.client_uid, result.image, result.image_name or "report.png"
        )
        action = {
            "type": "send_image",
            "target": target,
            "media_id": media_id,
            "content": result.reply or "图片通报",
            "at_user_ids": [],
            "at_all": False,
        }
        record.reply = f"{result.reply or '图片通报'}（图片 {media_id}）"
    elif result.file:
        media_id = _store_media(
            session,
            payload.client_uid,
            result.file,
            result.file_name or "export.xlsx",
            kind="file",
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        action = {
            "type": "send_file",
            "target": target,
            "media_id": media_id,
            "filename": result.file_name or "export.xlsx",
            "content": result.reply or "任务明细",
            "at_user_ids": [],
            "at_all": False,
        }
        record.reply = f"{result.reply or '任务明细'}（文件 {media_id}）"
    else:
        text = result.reply
        if (
            payload.sender_name
            and payload.conversation_type == "group"
            and result.command not in ("done_pending", "approve", "reject")
        ):
            text = f"@{payload.sender_name} {text}"
        action = {
            "type": "send_text",
            "target": target,
            "content": text,
            "at_user_ids": [],
            "at_all": False,
        }
    if result.at_names and payload.conversation_type == "group":
        from ..models import ConversationMember

        members = session.scalars(
            select(ConversationMember).where(
                ConversationMember.client_uid == payload.client_uid,
                ConversationMember.conversation_id == payload.conversation_id,
            )
        ).all()
        user_ids = [
            member.user_id
            for member in members
            if (member.name or "").strip() in result.at_names
        ]
        if user_ids:
            action["at_user_ids"] = user_ids

    delivery = enqueue(session, payload.client_uid, action, f"reply-inbound-{record.id}")
    followup_id = ""
    if result.followup_image:
        followup_media = _store_media(
            session,
            payload.client_uid,
            result.followup_image,
            result.followup_name or "report.png",
        )
        followup_action = {
            "type": "send_image",
            "target": target,
            "media_id": followup_media,
            "content": "最新任务进度",
            "at_user_ids": [],
            "at_all": False,
        }
        followup = enqueue(
            session, payload.client_uid, followup_action, f"reply-inbound-{record.id}-progress"
        )
        followup_id = followup.delivery_id
    session.flush()
    await manager.wake(payload.client_uid)
    return {
        "stored": True,
        "replied": True,
        "command": result.command,
        "error": result.error,
        "delivery_id": delivery.delivery_id,
        "followup_delivery_id": followup_id,
    }


@admin_router.get("/inbound")
def list_inbound(
    client_uid: str = Query(default=""),
    limit: int = Query(default=50),
    session: Session = Depends(get_db),
) -> dict:
    query = select(InboundMessage).order_by(InboundMessage.created_at.desc()).limit(
        max(1, min(limit, 300))
    )
    if client_uid:
        query = query.where(InboundMessage.client_uid == client_uid)
    items = [
        {
            "id": item.id,
            "client_uid": item.client_uid,
            "conversation_id": item.conversation_id,
            "conversation_type": item.conversation_type,
            "sender_name": item.sender_name,
            "content": item.content,
            "message_type": item.message_type,
            "command": item.command,
            "handled": bool(item.handled),
            "reply": item.reply,
            "error": item.error,
            "created_at": item.created_at.isoformat() + "Z",
        }
        for item in session.scalars(query).all()
    ]
    return {"items": items}


@admin_router.get("/team-groups")
def list_team_groups(session: Session = Depends(get_db)) -> dict:
    from ..models import Conversation, TeamBinding

    bindings = {
        item.conversation_id: item.team_code
        for item in session.scalars(select(TeamBinding)).all()
    }
    groups = session.scalars(
        select(Conversation).where(Conversation.conversation_type == "group")
    ).all()
    return {
        "items": [
            {
                "conversation_id": group.conversation_id,
                "conversation_name": group.conversation_name,
                "client_uid": group.client_uid,
                "team_code": bindings.get(group.conversation_id, "default"),
            }
            for group in groups
        ]
    }


@admin_router.put("/team-groups")
def update_team_group(body: dict, session: Session = Depends(get_db)) -> dict:
    from ..models import TeamBinding

    conversation_id = str(body.get("conversation_id") or "").strip()
    team_code = str(body.get("team_code") or "default").strip()
    if not conversation_id:
        raise HTTPException(status_code=400, detail="conversation_id_required")
    binding = session.get(TeamBinding, conversation_id)
    if binding is None:
        binding = TeamBinding(conversation_id=conversation_id, team_code=team_code)
        session.add(binding)
    else:
        binding.team_code = team_code
    session.flush()
    return {"conversation_id": conversation_id, "team_code": team_code}


@admin_router.post("/inbound/simulate")
async def simulate_inbound(payload: InboundIn, session: Session = Depends(get_db)) -> dict:
    client = session.get(Client, payload.client_uid)
    if client is None:
        raise HTTPException(status_code=404, detail="client_not_found")
    return await receive_inbound(payload, session)
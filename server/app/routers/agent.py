from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Client, Conversation, ConversationMember, Delivery, new_id
from ..schemas import AckIn, ClaimIn, DirectoryIn, HeartbeatIn, RegisterIn, StartIn
from ..security import require_agent
from ..services.delivery import ack, claim, heartbeat, serialize, start
from ..ws_manager import manager

router = APIRouter(prefix="/v1", dependencies=[Depends(require_agent)])


def _client_uid(agent_id: str, client_id: str) -> str:
    return f"{agent_id or 'agent'}:{client_id or 'client'}"


def _upsert_client(session: Session, payload: RegisterIn) -> Client:
    uid = _client_uid(payload.agent_id, payload.client_id)
    client = session.get(Client, uid)
    if client is None:
        client = Client(client_uid=uid)
        session.add(client)
    client.agent_id = payload.agent_id
    client.client_id = payload.client_id
    client.account_id = payload.account_id
    client.account_name = payload.account_name
    client.version = payload.version
    client.status = "online"
    client.supported_actions = json.dumps(payload.supported_actions, ensure_ascii=False)
    client.last_seen_at = datetime.utcnow()
    session.flush()
    return client


@router.post("/clients/register")
def register(payload: RegisterIn, session: Session = Depends(get_db)) -> dict:
    client = _upsert_client(session, payload)
    incoming: set[str] = set()
    for group in payload.groups:
        conv = _save_conversation(session, client.client_uid, group, "group")
        if conv is not None:
            incoming.add(conv.conversation_id)
    for conv in payload.conversations:
        saved = _save_conversation(
            session, client.client_uid, conv, str(conv.get("conversation_type") or "internal_contact")
        )
        if saved is not None:
            incoming.add(saved.conversation_id)
    if payload.directory_complete and incoming:
        session.execute(
            delete(Conversation).where(
                Conversation.client_uid == client.client_uid,
                Conversation.conversation_id.notin_(incoming),
            )
        )
    for conversation_id, members in (payload.members or {}).items():
        session.execute(
            delete(ConversationMember).where(
                ConversationMember.client_uid == client.client_uid,
                ConversationMember.conversation_id == conversation_id,
            )
        )
        for member in members or []:
            user_id = str(member.get("user_id") or "").strip()
            name = str(member.get("name") or "").strip()
            if user_id and name:
                session.add(
                    ConversationMember(
                        client_uid=client.client_uid,
                        conversation_id=conversation_id,
                        user_id=user_id,
                        name=name,
                    )
                )
    session.flush()
    return {"client_uid": client.client_uid, "server_time": datetime.utcnow().isoformat() + "Z"}


def _save_conversation(
    session: Session, client_uid: str, item: dict, default_type: str
) -> Conversation | None:
    conv_id = str(item.get("conversation_id") or item.get("group_id") or "").strip()
    if not conv_id:
        return None
    conv = session.scalar(
        select(Conversation).where(
            Conversation.client_uid == client_uid, Conversation.conversation_id == conv_id
        )
    )
    if conv is None:
        conv = Conversation(client_uid=client_uid, conversation_id=conv_id)
        session.add(conv)
    conv.conversation_type = str(item.get("conversation_type") or default_type)
    conv.conversation_name = str(item.get("conversation_name") or item.get("group_name") or "")
    conv.sendable = 1 if item.get("sendable", True) else 0
    conv.updated_at = datetime.utcnow()
    return conv


@router.post("/directory/groups")
def sync_groups(payload: DirectoryIn, session: Session = Depends(get_db)) -> dict:
    for item in payload.items:
        _save_conversation(session, payload.client_uid, item, "group")
    session.flush()
    return {"saved": len(payload.items)}


@router.post("/directory/conversations")
def sync_conversations(payload: DirectoryIn, session: Session = Depends(get_db)) -> dict:
    for item in payload.items:
        _save_conversation(
            session,
            payload.client_uid,
            item,
            str(item.get("conversation_type") or "internal_contact"),
        )
    session.flush()
    return {"saved": len(payload.items)}


@router.post("/deliveries/claim")
async def claim_delivery(payload: ClaimIn, session: Session = Depends(get_db)) -> dict:
    delivery = claim(
        session,
        payload.client_uid,
        payload.owner_token,
        max(5, min(payload.lease_seconds, 300)),
        payload.supported_action_types,
    )
    if delivery is None:
        return {"delivery": None}
    data = serialize(delivery, include_payload=True)
    data["payload_sha256"] = delivery.payload_sha256
    return {"delivery": data}


@router.post("/deliveries/{delivery_id}/start")
def start_delivery(delivery_id: str, payload: StartIn, session: Session = Depends(get_db)) -> dict:
    try:
        delivery = start(
            session,
            delivery_id,
            payload.owner_token,
            payload.payload_sha256,
            max(10, min(payload.lease_seconds, 300)),
        )
    except Exception as exc:
        raise HTTPException(status_code=getattr(exc, "status_code", 400), detail=str(exc))
    return {"delivery_id": delivery.delivery_id, "attempt_id": delivery.attempt_id}


@router.post("/deliveries/{delivery_id}/heartbeat")
def heartbeat_delivery(
    delivery_id: str, payload: HeartbeatIn, session: Session = Depends(get_db)
) -> dict:
    try:
        delivery = heartbeat(
            session,
            delivery_id,
            payload.owner_token,
            payload.attempt_id,
            max(10, min(payload.lease_seconds, 300)),
        )
    except Exception as exc:
        raise HTTPException(status_code=getattr(exc, "status_code", 400), detail=str(exc))
    return {"delivery_id": delivery.delivery_id, "lease_expires_at": delivery.lease_expires_at.isoformat()}


@router.post("/deliveries/{delivery_id}/ack")
async def ack_delivery(delivery_id: str, payload: AckIn, session: Session = Depends(get_db)) -> dict:
    try:
        delivery = ack(
            session,
            delivery_id,
            payload.owner_token,
            payload.attempt_id,
            payload.outcome,
            payload.provider_reference,
            payload.error_code,
            payload.error_message,
        )
    except Exception as exc:
        raise HTTPException(status_code=getattr(exc, "status_code", 400), detail=str(exc))
    await manager.send(delivery.client_uid, {"type": "delivery_updated", "delivery_id": delivery.delivery_id})
    return {"delivery_id": delivery.delivery_id, "status": delivery.status, "outcome": delivery.outcome}


@router.get("/deliveries/{delivery_id}")
def get_delivery(
    delivery_id: str,
    include_payload: bool = Query(default=True),
    session: Session = Depends(get_db),
) -> dict:
    delivery = session.get(Delivery, delivery_id)
    if delivery is None:
        raise HTTPException(status_code=404, detail="delivery_not_found")
    return serialize(delivery, include_payload=include_payload)
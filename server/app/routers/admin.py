from __future__ import annotations

import json
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    Client,
    Conversation,
    Delivery,
    DELIVERY_COMPLETED,
    DELIVERY_FAILED,
    DELIVERY_PENDING,
)
from ..schemas import LoginIn, SendIn
from ..security import require_admin
from ..services.delivery import enqueue, serialize
from ..ws_manager import manager

public_router = APIRouter(prefix="/api")
router = APIRouter(prefix="/api", dependencies=[Depends(require_admin)])


@public_router.post("/auth/login")
def login(payload: LoginIn) -> dict:
    from ..config import settings

    if payload.token != settings.admin_token:
        raise HTTPException(status_code=403, detail="invalid_admin_token")
    return {"ok": True, "role": "admin"}


@router.get("/overview")
def overview(session: Session = Depends(get_db)) -> dict:
    since = datetime.utcnow() - timedelta(days=1)
    total = session.scalar(select(func.count(Delivery.delivery_id))) or 0
    completed = (
        session.scalar(
            select(func.count(Delivery.delivery_id)).where(Delivery.status == DELIVERY_COMPLETED)
        )
        or 0
    )
    failed = (
        session.scalar(
            select(func.count(Delivery.delivery_id)).where(Delivery.status == DELIVERY_FAILED)
        )
        or 0
    )
    pending = (
        session.scalar(
            select(func.count(Delivery.delivery_id)).where(Delivery.status == DELIVERY_PENDING)
        )
        or 0
    )
    last_day = (
        session.scalar(select(func.count(Delivery.delivery_id)).where(Delivery.created_at >= since))
        or 0
    )
    clients = session.scalars(select(Client)).all()
    return {
        "deliveries": {
            "total": total,
            "completed": completed,
            "failed": failed,
            "pending": pending,
            "last_24h": last_day,
        },
        "clients": {
            "total": len(clients),
            "online": sum(1 for item in clients if manager.online(item.client_uid)),
        },
        "conversations": session.scalar(select(func.count(Conversation.id))) or 0,
        "generated_at": datetime.utcnow().isoformat() + "Z",
    }


@router.get("/clients")
def list_clients(session: Session = Depends(get_db)) -> dict:
    items = []
    for client in session.scalars(select(Client).order_by(Client.created_at.desc())).all():
        items.append(
            {
                "client_uid": client.client_uid,
                "agent_id": client.agent_id,
                "client_id": client.client_id,
                "account_id": client.account_id,
                "account_name": client.account_name,
                "version": client.version,
                "status": "online" if manager.online(client.client_uid) else "offline",
                "supported_actions": json.loads(client.supported_actions or "[]"),
                "last_seen_at": client.last_seen_at.isoformat() + "Z" if client.last_seen_at else None,
            }
        )
    return {"items": items}


@router.get("/conversations")
def list_conversations(
    client_uid: str = Query(default=""),
    conversation_type: str = Query(default=""),
    session: Session = Depends(get_db),
) -> dict:
    query = select(Conversation).order_by(Conversation.conversation_name.asc())
    if client_uid:
        query = query.where(Conversation.client_uid == client_uid)
    if conversation_type:
        query = query.where(Conversation.conversation_type == conversation_type)
    items = [
        {
            "client_uid": item.client_uid,
            "conversation_id": item.conversation_id,
            "conversation_type": item.conversation_type,
            "conversation_name": item.conversation_name,
            "sendable": bool(item.sendable),
        }
        for item in session.scalars(query).all()
    ]
    return {"items": items}


@router.get("/conversation-members")
def list_conversation_members(
    conversation_id: str = Query(default=""),
    client_uid: str = Query(default=""),
    session: Session = Depends(get_db),
) -> dict:
    from ..models import ConversationMember

    query = select(ConversationMember)
    if conversation_id:
        query = query.where(ConversationMember.conversation_id == conversation_id)
    if client_uid:
        query = query.where(ConversationMember.client_uid == client_uid)
    items = [
        {"user_id": item.user_id, "name": item.name, "conversation_id": item.conversation_id}
        for item in session.scalars(query.limit(1000)).all()
    ]
    return {"items": items}


@router.get("/deliveries")
def list_deliveries(
    client_uid: str = Query(default=""),
    status: str = Query(default=""),
    limit: int = Query(default=50),
    session: Session = Depends(get_db),
) -> dict:
    query = select(Delivery).order_by(Delivery.created_at.desc()).limit(max(1, min(limit, 200)))
    if client_uid:
        query = query.where(Delivery.client_uid == client_uid)
    if status:
        query = query.where(Delivery.status == status)
    return {"items": [serialize(item, include_payload=True) for item in session.scalars(query).all()]}


@router.get("/deliveries/{delivery_id}")
def get_delivery(delivery_id: str, session: Session = Depends(get_db)) -> dict:
    delivery = session.get(Delivery, delivery_id)
    if delivery is None:
        raise HTTPException(status_code=404, detail="delivery_not_found")
    return serialize(delivery, include_payload=True)


@router.post("/send")
async def send_message(payload: SendIn, session: Session = Depends(get_db)) -> dict:
    client = session.get(Client, payload.client_uid)
    if client is None:
        raise HTTPException(status_code=404, detail="client_not_found")
    action = {
        "type": payload.action_type,
        "target": {
            "conversation_id": payload.conversation_id,
            "conversation_type": payload.conversation_type,
            "client_uid": payload.client_uid,
            "agent_id": client.agent_id,
            "client_id": client.client_id,
            "account_id": client.account_id,
        },
        "content": payload.content,
        "at_user_ids": payload.at_user_ids,
        "at_all": payload.at_all,
    }
    if payload.media_id:
        action["media_id"] = payload.media_id
    delivery = enqueue(session, payload.client_uid, action, payload.idempotency_key)
    session.flush()
    online = await manager.wake(payload.client_uid)
    return {**serialize(delivery, include_payload=True), "notified_connections": online}


@router.post("/deliveries/{delivery_id}/retry")
async def retry_delivery(delivery_id: str, session: Session = Depends(get_db)) -> dict:
    delivery = session.get(Delivery, delivery_id)
    if delivery is None:
        raise HTTPException(status_code=404, detail="delivery_not_found")
    delivery.status = DELIVERY_PENDING
    delivery.outcome = ""
    delivery.owner_token = ""
    delivery.lease_expires_at = None
    session.flush()
    await manager.wake(delivery.client_uid)
    return serialize(delivery, include_payload=True)
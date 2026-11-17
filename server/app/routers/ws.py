from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from ..config import settings
from ..db import SessionLocal
from ..models import Client, Conversation, Delivery, DELIVERY_PENDING
from ..ws_manager import manager

router = APIRouter()


def _client_uid(agent_id: str, client_id: str) -> str:
    return f"{agent_id or 'agent'}:{client_id or 'client'}"


def _mark_offline(client_uid: str) -> None:
    with SessionLocal() as session:
        client = session.get(Client, client_uid)
        if client is not None:
            client.status = "offline"
            session.commit()


def _has_pending(client_uid: str) -> bool:
    with SessionLocal() as session:
        row = session.execute(
            select(Delivery.delivery_id)
            .where(Delivery.client_uid == client_uid, Delivery.status == DELIVERY_PENDING)
            .limit(1)
        ).first()
        return row is not None


@router.websocket("/ws/agent")
async def agent_socket(ws: WebSocket, token: str = Query(default="")) -> None:
    if token != settings.agent_token:
        await ws.close(code=4403, reason="invalid_agent_token")
        return
    await ws.accept()
    client_uid: str | None = None
    try:
        while True:
            raw = await ws.receive_text()
            try:
                message = json.loads(raw)
            except (TypeError, ValueError):
                await ws.send_json({"type": "error", "error": "invalid_json"})
                continue
            message_type = message.get("type")
            if message_type == "register":
                candidate = _client_uid(
                    str(message.get("agent_id") or ""), str(message.get("client_id") or "")
                )
                if client_uid and client_uid != candidate:
                    await manager.disconnect(client_uid, ws)
                client_uid = candidate
                with SessionLocal() as session:
                    client = session.get(Client, client_uid)
                    if client is not None:
                        client.status = "online"
                        client.last_seen_at = datetime.utcnow()
                        session.commit()
                await manager.connect(client_uid, ws)
                await ws.send_json(
                    {
                        "type": "register_ack",
                        "delivery_mode": "durable_v1",
                        "client_uid": client_uid,
                        "server_time": datetime.utcnow().isoformat() + "Z",
                    }
                )
                if _has_pending(client_uid):
                    await manager.wake(client_uid)
            elif message_type == "ping":
                if client_uid:
                    with SessionLocal() as session:
                        client = session.get(Client, client_uid)
                        if client is not None:
                            client.status = "online"
                            client.last_seen_at = datetime.utcnow()
                            session.commit()
                await ws.send_json({"type": "pong"})
            elif message_type == "pong":
                continue
            else:
                await ws.send_json({"type": "error", "error": "unknown_message_type"})
    except WebSocketDisconnect:
        pass
    finally:
        if client_uid:
            await manager.disconnect(client_uid, ws)
            if not manager.online(client_uid):
                _mark_offline(client_uid)
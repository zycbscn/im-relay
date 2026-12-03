from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ..security import require_admin
from ..services import agent_control, taskbot

router = APIRouter(prefix="/api", dependencies=[Depends(require_admin)])


class AgentConfigIn(BaseModel):
    server: dict | None = None
    identity: dict | None = None
    channel: dict | None = None
    claim_interval: float | None = None
    lease_seconds: int | None = None
    execution_lease_seconds: int | None = None
    heartbeat_seconds: int | None = None


@router.get("/settings/agent")
def get_agent_settings() -> dict:
    return {"config": agent_control.read_config(), "status": agent_control.status()}


@router.put("/settings/agent")
async def save_agent_settings(payload: AgentConfigIn) -> dict:
    patch = {key: value for key, value in payload.model_dump().items() if value is not None}
    config = agent_control.write_config(patch)
    if payload.claim_interval is not None:
        config["claim_interval"] = payload.claim_interval
    return {"ok": True, "config": config, "status": agent_control.status()}


@router.get("/agent/status")
def agent_status() -> dict:
    return agent_control.status()


@router.post("/agent/start")
def agent_start() -> dict:
    try:
        return agent_control.start()
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/agent/stop")
def agent_stop() -> dict:
    return agent_control.stop()


@router.post("/agent/refresh-directory")
async def agent_refresh_directory() -> dict:
    from ..ws_manager import manager

    config = agent_control.read_config()
    identity = config.get("identity", {})
    client_uid = (
        f"{identity.get('agent_id', 'agent-local')}:"
        f"{identity.get('client_id', 'client-local')}"
    )
    sent = await manager.send(client_uid, {"type": "refresh_directory"})
    return {"sent": sent, "client_uid": client_uid}


@router.post("/agent/restart")
def agent_restart() -> dict:
    try:
        return agent_control.restart()
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/agent/logs")
def agent_logs(lines: int = Query(default=200)) -> dict:
    return {"content": agent_control.tail_log(lines)}


@router.get("/settings/taskbot")
async def taskbot_settings() -> dict:
    def probe() -> dict:
        try:
            with taskbot._client() as client:  # noqa: SLF001
                response = client.get("/api/scheduler/status")
                response.raise_for_status()
                return {"available": True, "base_url": taskbot.TASKBOT_BASE, "detail": response.json()}
        except Exception as exc:
            return {"available": False, "base_url": taskbot.TASKBOT_BASE, "detail": str(exc)}

    return await asyncio.to_thread(probe)
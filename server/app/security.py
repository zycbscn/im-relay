from __future__ import annotations

from fastapi import Header, HTTPException


def _extract_bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="missing_bearer_token")
    return authorization[7:].strip()


def require_agent(authorization: str | None = Header(default=None)) -> str:
    from .config import settings

    token = _extract_bearer(authorization)
    if token != settings.agent_token:
        raise HTTPException(status_code=403, detail="invalid_agent_token")
    return token


def require_admin(authorization: str | None = Header(default=None)) -> str:
    from .config import settings

    token = _extract_bearer(authorization)
    if token != settings.admin_token:
        raise HTTPException(status_code=403, detail="invalid_admin_token")
    return token
def require_agent_or_admin(authorization: str | None = Header(default=None)) -> str:
    from .config import settings

    token = _extract_bearer(authorization)
    if token in (settings.agent_token, settings.admin_token):
        return token
    raise HTTPException(status_code=403, detail="invalid_token")
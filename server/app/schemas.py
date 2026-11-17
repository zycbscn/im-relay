from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class RegisterIn(BaseModel):
    agent_id: str = ""
    client_id: str = ""
    account_id: str = ""
    account_name: str = ""
    version: str = ""
    supported_actions: list[str] = Field(default_factory=list)
    groups: list[dict[str, Any]] = Field(default_factory=list)
    conversations: list[dict[str, Any]] = Field(default_factory=list)
    members: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    directory_complete: bool = False


class RegisterOut(BaseModel):
    client_uid: str
    server_time: str


class DirectoryIn(BaseModel):
    client_uid: str
    items: list[dict[str, Any]] = Field(default_factory=list)


class ClaimIn(BaseModel):
    client_uid: str
    owner_token: str
    lease_seconds: int = 60
    supported_action_types: list[str] = Field(default_factory=list)


class StartIn(BaseModel):
    owner_token: str
    payload_sha256: str = ""
    lease_seconds: int = 120


class HeartbeatIn(BaseModel):
    owner_token: str
    attempt_id: int = 0
    lease_seconds: int = 120


class AckIn(BaseModel):
    owner_token: str
    attempt_id: int = 0
    outcome: str
    provider_reference: str = ""
    error_code: str = ""
    error_message: str = ""


class SendIn(BaseModel):
    client_uid: str
    conversation_id: str
    conversation_type: str = "group"
    action_type: str = "send_text"
    content: str = ""
    media_id: str | None = None
    at_user_ids: list[str] = Field(default_factory=list)
    at_all: bool = False
    idempotency_key: str = ""


class LoginIn(BaseModel):
    token: str
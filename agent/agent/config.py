from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass
class ServerConfig:
    base_url: str = "http://127.0.0.1:8000"
    token: str = "dev-agent-token"
    timeout: float = 15.0


@dataclass
class IdentityConfig:
    agent_id: str = "agent-local"
    client_id: str = "client-local"
    account_id: str = ""
    version: str = "0.1.0"


@dataclass
class WeworkConfig:
    install_path: str = r"C:\WXWork\WXWork.exe"
    version: str = "4.0.8.6027"
    smart: bool = True
    wait_login_seconds: int = 45
    warmup_seconds: float = 2.0


@dataclass
class ChannelConfig:
    type: str = "mock"
    wework: WeworkConfig = field(default_factory=WeworkConfig)


@dataclass
class AgentConfig:
    server: ServerConfig = field(default_factory=ServerConfig)
    identity: IdentityConfig = field(default_factory=IdentityConfig)
    channel: ChannelConfig = field(default_factory=ChannelConfig)
    claim_interval: float = 2.0
    lease_seconds: int = 60
    execution_lease_seconds: int = 120
    heartbeat_seconds: int = 30


def _section(data: dict, name: str) -> dict:
    value = data.get(name)
    return value if isinstance(value, dict) else {}


def load_config(path: str | None = None) -> AgentConfig:
    config_path = Path(path or os.environ.get("IM_RELAY_AGENT_CONFIG", BASE_DIR / "config.yaml"))
    raw: dict = {}
    if config_path.exists():
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    server = _section(raw, "server")
    identity = _section(raw, "identity")
    channel = _section(raw, "channel")
    wework = _section(channel, "wework")
    return AgentConfig(
        server=ServerConfig(
            base_url=str(server.get("base_url") or "http://127.0.0.1:8000").rstrip("/"),
            token=str(server.get("token") or "dev-agent-token"),
            timeout=float(server.get("timeout") or 15.0),
        ),
        identity=IdentityConfig(
            agent_id=str(identity.get("agent_id") or "agent-local"),
            client_id=str(identity.get("client_id") or "client-local"),
            account_id=str(identity.get("account_id") or ""),
            version=str(identity.get("version") or "0.1.0"),
        ),
        channel=ChannelConfig(
            type=str(channel.get("type") or "mock"),
            wework=WeworkConfig(
                install_path=str(wework.get("install_path") or r"C:\WXWork\WXWork.exe"),
                version=str(wework.get("version") or "4.0.8.6027"),
                smart=bool(wework.get("smart", True)),
                wait_login_seconds=int(wework.get("wait_login_seconds") or 45),
                warmup_seconds=float(wework.get("warmup_seconds") or 2.0),
            ),
        ),
        claim_interval=float(raw.get("claim_interval") or 2.0),
        lease_seconds=int(raw.get("lease_seconds") or 60),
        execution_lease_seconds=int(raw.get("execution_lease_seconds") or 120),
        heartbeat_seconds=int(raw.get("heartbeat_seconds") or 30),
    )
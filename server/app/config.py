from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("IM_RELAY_DATA_DIR", BASE_DIR / "data"))


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    database_url: str = os.environ.get(
        "IM_RELAY_DB_URL", f"sqlite:///{(DATA_DIR / 'relay.db').as_posix()}"
    )
    agent_token: str = os.environ.get("IM_RELAY_AGENT_TOKEN", "dev-agent-token")
    admin_token: str = os.environ.get("IM_RELAY_ADMIN_TOKEN", "dev-admin-token")
    claim_lease_seconds: int = _int("IM_RELAY_CLAIM_LEASE", 60)
    execution_lease_seconds: int = _int("IM_RELAY_EXEC_LEASE", 120)
    media_dir: Path = Path(os.environ.get("IM_RELAY_MEDIA_DIR", DATA_DIR / "media"))
    media_max_bytes: int = _int("IM_RELAY_MEDIA_MAX", 50 * 1024 * 1024)
    ws_ping_seconds: int = _int("IM_RELAY_WS_PING", 20)
    cors_origins: tuple[str, ...] = tuple(
        item.strip()
        for item in os.environ.get(
            "IM_RELAY_CORS", "http://localhost:5173,http://127.0.0.1:5173"
        ).split(",")
        if item.strip()
    )


settings = Settings()
DATA_DIR.mkdir(parents=True, exist_ok=True)
settings.media_dir.mkdir(parents=True, exist_ok=True)
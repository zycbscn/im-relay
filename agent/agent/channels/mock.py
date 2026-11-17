from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .base import ChannelAdapter, InboundMessage, SendResult

BASE_DIR = Path(__file__).resolve().parent.parent.parent
OUTBOX = BASE_DIR / "data" / "mock_outbox.jsonl"


class MockChannel(ChannelAdapter):
    name = "mock"
    supported_actions = {"send_text", "send_image", "send_file"}

    def __init__(self) -> None:
        super().__init__()
        self.started = False
        OUTBOX.parent.mkdir(parents=True, exist_ok=True)

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.started = False

    def directory(self) -> dict[str, list[dict[str, Any]]]:
        return {
            "groups": [
                {"conversation_id": "R:mock-group-1", "group_name": "Mock 测试群"},
                {"conversation_id": "R:mock-group-2", "group_name": "Mock 通报群"},
            ],
            "conversations": [
                {
                    "conversation_id": "S:mock-self",
                    "conversation_type": "self",
                    "conversation_name": "自己",
                    "sendable": True,
                },
                {
                    "conversation_id": "S:mock-contact-1",
                    "conversation_type": "internal_contact",
                    "conversation_name": "Mock 同事",
                    "sendable": True,
                },
            ],
        }

    def _record(self, record: dict[str, Any]) -> None:
        record["at"] = datetime.utcnow().isoformat() + "Z"
        with OUTBOX.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")

    def send_text(
        self,
        target: dict[str, Any],
        content: str,
        at_user_ids: list[str] | None = None,
        at_all: bool = False,
    ) -> SendResult:
        self._record(
            {
                "kind": "text",
                "conversation_id": target.get("conversation_id"),
                "conversation_type": target.get("conversation_type"),
                "content": content,
                "at_user_ids": at_user_ids or [],
                "at_all": bool(at_all),
            }
        )
        return SendResult("performed", provider_reference="mock", primitive_invoked=True, primitive_name="send_text")

    def send_image(self, target: dict[str, Any], path: str) -> SendResult:
        self._record({"kind": "image", "conversation_id": target.get("conversation_id"), "path": path})
        return SendResult("performed", provider_reference="mock", primitive_invoked=True, primitive_name="send_image")

    def send_file(self, target: dict[str, Any], path: str) -> SendResult:
        self._record({"kind": "file", "conversation_id": target.get("conversation_id"), "path": path})
        return SendResult("performed", provider_reference="mock", primitive_invoked=True, primitive_name="send_file")

    def simulate_inbound(self, conversation_id: str, sender_name: str, content: str) -> None:
        self.emit_inbound(
            InboundMessage(
                conversation_id=conversation_id,
                conversation_type="group" if conversation_id.startswith("R:") else "internal_contact",
                sender_id="mock-sender",
                sender_name=sender_name,
                content=content,
                created_at=datetime.utcnow().isoformat() + "Z",
            )
        )
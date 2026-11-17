from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class SendResult:
    outcome: str
    provider_reference: str = ""
    error_code: str = ""
    error_message: str = ""
    primitive_invoked: bool = False
    primitive_name: str = ""

    @property
    def ok(self) -> bool:
        return self.outcome == "performed"

    def as_dict(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "provider_reference": self.provider_reference,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "primitive_invoked": self.primitive_invoked,
            "primitive_name": self.primitive_name,
        }


@dataclass
class InboundMessage:
    conversation_id: str
    conversation_type: str
    sender_id: str
    sender_name: str
    content: str
    message_type: str = "text"
    message_id: str = ""
    created_at: str = ""
    is_at: bool = False
    at_list: list[str] = field(default_factory=list)
    is_self: bool = False


class ChannelAdapter:
    name = "base"
    supported_actions: set[str] = {"send_text"}

    def __init__(self) -> None:
        self._inbound_handler: Callable[[InboundMessage], None] | None = None
        self._reconnect_handler: Callable[[], None] | None = None

    def on_inbound(self, handler: Callable[[InboundMessage], None]) -> None:
        self._inbound_handler = handler

    def emit_inbound(self, message: InboundMessage) -> None:
        if self._inbound_handler is not None:
            try:
                self._inbound_handler(message)
            except Exception:
                pass

    def on_reconnect(self, handler: Callable[[], None]) -> None:
        self._reconnect_handler = handler

    def emit_reconnect(self) -> None:
        if self._reconnect_handler is not None:
            try:
                self._reconnect_handler()
            except Exception:
                pass

    def start(self) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    def directory(self) -> dict[str, list[dict[str, Any]]]:
        return {"groups": [], "conversations": []}

    def send_text(
        self,
        target: dict[str, Any],
        content: str,
        at_user_ids: list[str] | None = None,
        at_all: bool = False,
    ) -> SendResult:
        raise NotImplementedError

    def send_image(self, target: dict[str, Any], path: str) -> SendResult:
        return SendResult("not_performed", error_code="unsupported_action", error_message="send_image not supported")

    def send_file(self, target: dict[str, Any], path: str) -> SendResult:
        return SendResult("not_performed", error_code="unsupported_action", error_message="send_file not supported")
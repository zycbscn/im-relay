from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

from .channels.base import ChannelAdapter, SendResult
from .config import AgentConfig
from .relay import RelayClient, RelayError

logger = logging.getLogger("im-relay-agent")

BASE_DIR = Path(__file__).resolve().parent.parent
MEDIA_DIR = BASE_DIR / "data" / "media"
STOP_FILE = BASE_DIR / "data" / "stop.flag"


class AgentRunner:
    def __init__(self, config: AgentConfig, channel: ChannelAdapter) -> None:
        self.config = config
        self.channel = channel
        self.relay = RelayClient(config)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._stop_reason = ""

    def _on_event(self, message: dict) -> None:
        if message.get("type") == "delivery_available":
            self._wake.set()

    def _on_reconnect(self) -> None:
        try:
            directory = self.channel.directory()
            self.relay.register(directory, sorted(self.channel.supported_actions), True)
            self.relay.sync_directory(directory)
            logger.info("channel re-registered after reinject")
        except Exception:
            logger.exception("re-register after reinject failed")

    def _on_inbound(self, message) -> None:
        try:
            self.relay.send_inbound(
                {
                    "conversation_id": message.conversation_id,
                    "conversation_type": message.conversation_type,
                    "sender_id": message.sender_id,
                    "sender_name": message.sender_name,
                    "content": message.content,
                    "message_type": message.message_type,
                    "message_id": message.message_id,
                    "is_at": message.is_at,
                    "at_list": message.at_list,
                    "is_self": message.is_self,
                }
            )
        except Exception:
            logger.warning("inbound forward failed", exc_info=True)

    def start(self) -> None:
        directory = self.channel.directory()
        complete = bool(directory.get("groups")) and bool(directory.get("conversations"))
        self.relay.register(directory, sorted(self.channel.supported_actions), complete)
        logger.info("registered as %s (directory_complete=%s)", self.relay.client_uid, complete)
        self.relay.sync_directory(directory)
        self.channel.on_inbound(self._on_inbound)
        self.channel.on_reconnect(self._on_reconnect)
        self.relay.start_ws(self._on_event)
        logger.info("websocket connected, waiting for deliveries")

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self.relay.stop_ws()
        try:
            self.channel.stop()
        except Exception:
            pass

    def run_forever(self) -> None:
        self._stop.clear()
        last_sync = time.time()
        while not self._stop.is_set():
            if time.time() - last_sync > 300:
                try:
                    directory = self.channel.directory()
                    self.relay.sync_directory(directory)
                    logger.info(
                        "directory refreshed: %d groups, %d conversations",
                        len(directory.get("groups", [])),
                        len(directory.get("conversations", [])),
                    )
                except Exception:
                    logger.warning("directory refresh failed", exc_info=True)
                last_sync = time.time()
            if STOP_FILE.exists():
                try:
                    STOP_FILE.unlink()
                except OSError:
                    pass
                self._stop_reason = "stop_flag"
                logger.warning("stop flag detected, exiting gracefully")
                self._stop.set()
                break
            try:
                self._process_once()
            except RelayError as exc:
                logger.warning("relay error %s", exc)
                time.sleep(3)
            except Exception as exc:
                logger.exception("agent loop error: %s", exc)
                time.sleep(3)
            self._wake.wait(timeout=self.config.claim_interval)
            self._wake.clear()

    def _process_once(self) -> None:
        owner_token = hashlib.sha256(f"{self.relay.client_uid}-{time.time()}".encode()).hexdigest()[:24]
        delivery = self.relay.claim(owner_token, sorted(self.channel.supported_actions))
        if not delivery:
            return
        delivery_id = str(delivery.get("delivery_id") or "")
        logger.info("claimed %s (%s)", delivery_id, delivery.get("action_type"))
        attempt_id = self.relay.start(
            delivery_id, owner_token, str(delivery.get("payload_sha256") or "")
        )
        heartbeat = threading.Thread(
            target=self._heartbeat_loop, args=(delivery_id, owner_token, attempt_id), daemon=True
        )
        heartbeat.start()
        result = self._execute(delivery)
        self.relay.ack(
            delivery_id,
            owner_token,
            attempt_id,
            result.outcome,
            result.provider_reference,
            result.error_code,
            result.error_message,
        )
        logger.info("acked %s outcome=%s", delivery_id, result.outcome)

    def _heartbeat_loop(self, delivery_id: str, owner_token: str, attempt_id: int) -> None:
        interval = max(5, self.config.heartbeat_seconds)
        while not self._stop.is_set():
            time.sleep(interval)
            try:
                self.relay.heartbeat(delivery_id, owner_token, attempt_id)
            except Exception:
                return

    def _execute(self, delivery: dict[str, Any]) -> SendResult:
        payload = delivery.get("payload") or {}
        target = payload.get("target") or {}
        action_type = str(payload.get("type") or delivery.get("action_type") or "send_text")
        try:
            if action_type == "send_text":
                return self.channel.send_text(
                    target,
                    str(payload.get("content") or ""),
                    payload.get("at_user_ids") or [],
                    bool(payload.get("at_all")),
                )
            if action_type in ("send_image", "send_file"):
                media_id = str(payload.get("media_id") or "")
                if not media_id:
                    return SendResult("not_performed", error_code="media_missing")
                filename = str(payload.get("filename") or "")
                suffix = Path(filename).suffix or (".png" if action_type == "send_image" else ".bin")
                unique = str(delivery.get("delivery_id") or "attempt")[:8]
                local = self.relay.download_media(
                    media_id, MEDIA_DIR / f"{media_id}-{unique}{suffix}"
                )
                if action_type == "send_image":
                    return self.channel.send_image(target, str(local))
                return self.channel.send_file(target, str(local))
            return SendResult(
                "not_performed",
                error_code="unsupported_action",
                error_message=f"unsupported action type {action_type}",
            )
        except Exception as exc:
            logger.exception("execute failed")
            return SendResult("uncertain", error_code="client_execution_interrupted", error_message=str(exc))
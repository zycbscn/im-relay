from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable

import requests

from .config import AgentConfig


class RelayError(RuntimeError):
    def __init__(self, status_code: int, detail: str) -> None:
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"{status_code}:{detail}")


class RelayClient:
    def __init__(self, config: AgentConfig) -> None:
        self.config = config
        self.session = requests.Session()
        self.client_uid = ""
        self._stop = threading.Event()
        self._ws_thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        return self.config.server.base_url

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.config.server.token}"}

    def _request(self, method: str, path: str, **kwargs) -> Any:
        response = self.session.request(
            method,
            f"{self.base_url}{path}",
            headers=self._headers(),
            timeout=self.config.server.timeout,
            **kwargs,
        )
        if response.status_code >= 400:
            raise RelayError(response.status_code, response.text[:500])
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    def register(
        self,
        directory: dict[str, list[dict[str, Any]]],
        supported_actions: list[str],
        directory_complete: bool = False,
    ) -> str:
        payload = {
            "agent_id": self.config.identity.agent_id,
            "client_id": self.config.identity.client_id,
            "account_id": self.config.identity.account_id,
            "account_name": "",
            "version": self.config.identity.version,
            "supported_actions": sorted(supported_actions),
            "groups": directory.get("groups", []),
            "conversations": directory.get("conversations", []),
            "members": directory.get("members", {}),
            "directory_complete": bool(directory_complete),
        }
        data = self._request("POST", "/v1/clients/register", json=payload)
        self.client_uid = str(data.get("client_uid") or "")
        return self.client_uid

    def sync_directory(self, directory: dict[str, list[dict[str, Any]]]) -> None:
        groups = directory.get("groups", [])
        conversations = directory.get("conversations", [])
        if groups:
            self._request(
                "POST", "/v1/directory/groups", json={"client_uid": self.client_uid, "items": groups}
            )
        if conversations:
            self._request(
                "POST",
                "/v1/directory/conversations",
                json={"client_uid": self.client_uid, "items": conversations},
            )

    def send_inbound(self, payload: dict[str, Any]) -> None:
        self._request("POST", "/v1/inbound", json={"client_uid": self.client_uid, **payload})

    def claim(self, owner_token: str, supported_actions: list[str]) -> dict | None:
        data = self._request(
            "POST",
            "/v1/deliveries/claim",
            json={
                "client_uid": self.client_uid,
                "owner_token": owner_token,
                "lease_seconds": self.config.lease_seconds,
                "supported_action_types": supported_actions,
            },
        )
        delivery = (data or {}).get("delivery")
        return delivery if isinstance(delivery, dict) else None

    def start(self, delivery_id: str, owner_token: str, payload_sha256: str) -> int:
        data = self._request(
            "POST",
            f"/v1/deliveries/{delivery_id}/start",
            json={
                "owner_token": owner_token,
                "payload_sha256": payload_sha256,
                "lease_seconds": self.config.execution_lease_seconds,
            },
        )
        return int((data or {}).get("attempt_id") or 0)

    def heartbeat(self, delivery_id: str, owner_token: str, attempt_id: int) -> None:
        self._request(
            "POST",
            f"/v1/deliveries/{delivery_id}/heartbeat",
            json={
                "owner_token": owner_token,
                "attempt_id": attempt_id,
                "lease_seconds": self.config.execution_lease_seconds,
            },
        )

    def ack(
        self,
        delivery_id: str,
        owner_token: str,
        attempt_id: int,
        outcome: str,
        provider_reference: str = "",
        error_code: str = "",
        error_message: str = "",
    ) -> dict:
        return self._request(
            "POST",
            f"/v1/deliveries/{delivery_id}/ack",
            json={
                "owner_token": owner_token,
                "attempt_id": attempt_id,
                "outcome": outcome,
                "provider_reference": provider_reference,
                "error_code": error_code,
                "error_message": error_message,
            },
        )

    def download_media(self, media_id: str, target: Path) -> Path:
        response = self.session.get(
            f"{self.base_url}/v1/media/{media_id}",
            headers=self._headers(),
            timeout=self.config.server.timeout,
        )
        if response.status_code >= 400:
            raise RelayError(response.status_code, "media_download_failed")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(response.content)
        return target

    def start_ws(self, on_event: Callable[[dict], None]) -> None:
        if self._ws_thread and self._ws_thread.is_alive():
            return
        self._stop.clear()
        self._ws_thread = threading.Thread(target=self._ws_loop, args=(on_event,), daemon=True)
        self._ws_thread.start()

    def stop_ws(self) -> None:
        self._stop.set()

    def _ws_loop(self, on_event: Callable[[dict], None]) -> None:
        from urllib.parse import urlparse

        from websockets.sync.client import connect

        parsed = urlparse(self.base_url)
        scheme = "wss" if parsed.scheme == "https" else "ws"
        url = f"{scheme}://{parsed.netloc}/ws/agent?token={self.config.server.token}"
        backoff = 1
        while not self._stop.is_set():
            try:
                with connect(url, open_timeout=15, close_timeout=5) as socket:
                    socket.send(
                        json.dumps(
                            {
                                "type": "register",
                                "agent_id": self.config.identity.agent_id,
                                "client_id": self.config.identity.client_id,
                                "account_id": self.config.identity.account_id,
                            }
                        )
                    )
                    backoff = 1
                    while not self._stop.is_set():
                        try:
                            raw = socket.recv(timeout=20)
                        except TimeoutError:
                            socket.send(json.dumps({"type": "ping"}))
                            continue
                        try:
                            message = json.loads(raw)
                        except (TypeError, ValueError):
                            continue
                        if message.get("type") in (
                            "delivery_available",
                            "delivery_updated",
                            "refresh_directory",
                        ):
                            on_event(message)
            except Exception:
                pass
            if self._stop.is_set():
                break
            time.sleep(backoff)
            backoff = min(backoff * 2, 30)
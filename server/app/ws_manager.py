from __future__ import annotations

import asyncio
import json
from collections import defaultdict

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, client_uid: str, ws: WebSocket) -> None:
        async with self._lock:
            self._connections[client_uid].add(ws)

    async def disconnect(self, client_uid: str, ws: WebSocket) -> None:
        async with self._lock:
            bucket = self._connections.get(client_uid)
            if not bucket:
                return
            bucket.discard(ws)
            if not bucket:
                self._connections.pop(client_uid, None)

    def online(self, client_uid: str) -> bool:
        return bool(self._connections.get(client_uid))

    def online_clients(self) -> list[str]:
        return [uid for uid, bucket in self._connections.items() if bucket]

    async def send(self, client_uid: str, message: dict) -> int:
        payload = json.dumps(message, ensure_ascii=False)
        sent = 0
        async with self._lock:
            targets = list(self._connections.get(client_uid, ()))
        for ws in targets:
            try:
                await ws.send_text(payload)
                sent += 1
            except Exception:
                await self.disconnect(client_uid, ws)
        return sent

    async def wake(self, client_uid: str) -> int:
        return await self.send(client_uid, {"type": "delivery_available"})

    async def broadcast(self, message: dict) -> int:
        total = 0
        for uid in list(self._connections):
            total += await self.send(uid, message)
        return total


manager = ConnectionManager()
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import WebSocket


class RealtimeHub:
    """In-memory WebSocket broadcast hub for instant phone <-> PC state updates."""

    def __init__(self) -> None:
        self._connections: dict[WebSocket, set[str]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket, user_id: str | None = None) -> None:
        await ws.accept()
        ids = {u.strip().lower() for u in (user_id or "").split(",") if u.strip()}
        async with self._lock:
            self._connections[ws] = ids

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._connections.pop(ws, None)

    async def broadcast(self, event: dict[str, Any]) -> None:
        async with self._lock:
            targets = list(self._connections.keys())
        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(event)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._connections.pop(ws, None)

    async def send_to_watchers(self, watcher_ids: list[str], event: dict[str, Any]) -> None:
        wanted = {w.strip().lower() for w in watcher_ids if w}
        if not wanted:
            return
        async with self._lock:
            targets = [ws for ws, uids in self._connections.items() if uids & wanted]
        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(event)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._connections.pop(ws, None)

    def connection_count(self) -> int:
        return len(self._connections)


hub = RealtimeHub()

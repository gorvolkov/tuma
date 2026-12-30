import asyncio
from collections import defaultdict
from typing import Optional

from fastapi import WebSocket

HISTORY_LIMIT = 50


class ChatManager:
    """Состояние в памяти: target -> {user_id: websocket}."""

    def __init__(self) -> None:
        self.rooms: dict[str, dict[int, WebSocket]] = defaultdict(dict)
        self.connections: dict[int, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    # --- рассылка ---------------------------------------------------------
    async def _send(self, ws: WebSocket, payload: dict) -> bool:
        try:
            await ws.send_json(payload)
            return True
        except Exception:
            return False

    async def broadcast(self, target: str, payload: dict, exclude: Optional[int] = None) -> None:
        async with self._lock:
            subs = self.rooms.get(target)
            if not subs:
                return
            dead: list[tuple[int, WebSocket]] = []
            for uid, ws in list(subs.items()):
                if uid == exclude:
                    continue
                if not await self._send(ws, payload):
                    dead.append((uid, ws))
            for uid, ws in dead:
                subs.pop(uid, None)
                self.connections.get(uid, set()).discard(ws)
            if not subs:
                self.rooms.pop(target, None)

    async def broadcast_all(self, payload: dict, exclude: Optional[int] = None) -> None:
        """Отправить событие всем подключённым клиентам, включая неподписанных."""
        async with self._lock:
            recipients: list[tuple[int, WebSocket]] = []
            seen: set[int] = set()
            for uid, sockets in self.connections.items():
                for ws in sockets:
                    if uid == exclude or id(ws) in seen:
                        continue
                    seen.add(id(ws))
                    recipients.append((uid, ws))
            dead: list[tuple[int, WebSocket]] = []
            for uid, ws in recipients:
                if not await self._send(ws, payload):
                    dead.append((uid, ws))
            for uid, ws in dead:
                self.connections.get(uid, set()).discard(ws)

    async def online_payload(self, target: str) -> dict:
        async with self._lock:
            subs = self.rooms.get(target) or {}
            return {"type": "online", "target": target, "users": list(subs.keys())}

    # --- подключения ------------------------------------------------------
    async def connect(self, user_id: int, ws: WebSocket) -> None:
        async with self._lock:
            self.connections[user_id].add(ws)

    async def disconnect(self, user_id: int, ws: WebSocket) -> None:
        async with self._lock:
            sockets = self.connections.get(user_id)
            if sockets is None:
                return
            sockets.discard(ws)
            if not sockets:
                self.connections.pop(user_id, None)

    async def close_user(self, user_id: int) -> None:
        async with self._lock:
            sockets = list(self.connections.get(user_id, ()))
        for ws in sockets:
            await self._send(ws, {"type": "account_deleted", "user_id": user_id})
            try:
                await ws.close(code=4001)
            except Exception:
                pass

    # --- подписки ---------------------------------------------------------
    async def subscribe(self, target: str, user_id: int, ws: WebSocket) -> None:
        async with self._lock:
            self.rooms[target][user_id] = ws

    async def unsubscribe(self, target: str, user_id: int) -> None:
        async with self._lock:
            subs = self.rooms.get(target)
            if not subs:
                return
            subs.pop(user_id, None)
            if not subs:
                self.rooms.pop(target, None)

    async def remove_target(self, target: str) -> None:
        async with self._lock:
            self.rooms.pop(target, None)

    def user_targets(self, user_id: int) -> list[str]:
        found = []
        for target, subs in self.rooms.items():
            if user_id in subs:
                found.append(target)
        return found


manager = ChatManager()

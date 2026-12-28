import asyncio
from collections import defaultdict
from typing import Optional

from fastapi import WebSocket

HISTORY_LIMIT = 50


class ChatManager:
    """Состояние в памяти: target -> {user_id: websocket}."""

    def __init__(self) -> None:
        self.rooms: dict[str, dict[int, WebSocket]] = defaultdict(dict)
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
            dead: list[int] = []
            for uid, ws in subs.items():
                if uid == exclude:
                    continue
                if not await self._send(ws, payload):
                    dead.append(uid)
            for uid in dead:
                subs.pop(uid, None)
            if not subs:
                self.rooms.pop(target, None)

    async def online_payload(self, target: str) -> dict:
        async with self._lock:
            subs = self.rooms.get(target) or {}
            return {"type": "online", "target": target, "users": list(subs.keys())}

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

    def user_targets(self, user_id: int) -> list[str]:
        found = []
        for target, subs in self.rooms.items():
            if user_id in subs:
                found.append(target)
        return found


manager = ChatManager()

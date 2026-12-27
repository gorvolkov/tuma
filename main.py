"""
Tuma — простой локальный веб-мессенджер.
FastAPI + WebSockets: общий чат в реальном времени со списком онлайн-участников.
"""
import asyncio
import re
from collections import deque
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

app = FastAPI(title="Tuma Messenger")

MAX_HISTORY = 50
NICKNAME_RE = re.compile(r"^[A-Za-zА-Яа-яЁё0-9_\-]{1,32}$")


class ChatManager:
    """Управляет подключениями, рассылкой и списком онлайн-участников."""

    def __init__(self) -> None:
        self.users: dict[str, WebSocket] = {}   # ник -> сокет
        self.history: deque[dict] = deque(maxlen=MAX_HISTORY)
        self._lock = asyncio.Lock()

    # --- рассылка ---------------------------------------------------------
    async def _send(self, ws: WebSocket, payload: dict) -> bool:
        try:
            await ws.send_json(payload)
            return True
        except Exception:
            return False

    async def broadcast(self, payload: dict, exclude: Optional[WebSocket] = None) -> None:
        async with self._lock:
            dead: list[str] = []
            for nick, ws in self.users.items():
                if ws is exclude:
                    continue
                if not await self._send(ws, payload):
                    dead.append(nick)
            for nick in dead:
                self.users.pop(nick, None)

    async def online_payload(self) -> dict:
        return {"type": "online", "users": list(self.users.keys())}

    # --- подключение / отключение ----------------------------------------
    async def add_user(self, nickname: str, ws: WebSocket) -> None:
        async with self._lock:
            self.users[nickname] = ws

    async def remove_user(self, nickname: str) -> None:
        async with self._lock:
            self.users.pop(nickname, None)

    def nickname_taken(self, nickname: str) -> bool:
        return nickname in self.users


manager = ChatManager()


@app.get("/")
async def index() -> FileResponse:
    return FileResponse("index.html")


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    nickname = (ws.query_params.get("nickname") or "").strip()
    await ws.accept()

    if not NICKNAME_RE.match(nickname):
        await ws.send_json({"type": "error", "message": "Некорректный никнейм."})
        await ws.close(code=4000)
        return
    if manager.nickname_taken(nickname):
        await ws.send_json({"type": "error", "message": f"Никнейм «{nickname}» уже занят."})
        await ws.close(code=4000)
        return

    await manager.add_user(nickname, ws)
    await ws.send_json({
        "type": "welcome",
        "nick": nickname,
        "users": list(manager.users.keys()),
        "history": list(manager.history),
    })
    await manager.broadcast({"type": "join", "nick": nickname}, exclude=ws)
    await manager.broadcast(await manager.online_payload(), exclude=ws)

    try:
        while True:
            raw = await ws.receive_json()
            text = (raw.get("text") or "").strip() if isinstance(raw, dict) else ""
            if not text:
                continue
            stamp = datetime.now().strftime("%H:%M")
            message = {"type": "chat", "from": nickname, "text": text, "time": stamp}
            manager.history.append(message)
            await manager.broadcast(message)
    except WebSocketDisconnect:
        pass
    finally:
        await manager.remove_user(nickname)
        await manager.broadcast({"type": "leave", "nick": nickname})
        await manager.broadcast(await manager.online_payload())

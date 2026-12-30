import datetime
import re
from typing import Optional

from fastapi import WebSocket, WebSocketDisconnect
from sqlalchemy import select

from app.auth import decode_access_token
from app.chat import HISTORY_LIMIT, manager
from app.db import AsyncSessionLocal
from app.models import Message, Room, User

TARGET_RE = re.compile(r"^(room:\d+|dm:\d+:\d+)$")
MAX_HISTORY_PAGE = 100


class WsState:
    def __init__(self, user_id: int, ws: WebSocket) -> None:
        self.user_id = user_id
        self.ws = ws
        self.targets: set[str] = set()
        self.login = ""


def _normalize_target(value: str) -> Optional[str]:
    """Вернуть канонический target или None для некорректного значения."""
    if not TARGET_RE.fullmatch(value):
        return None
    parts = value.split(":")
    if parts[0] == "room":
        room_id = int(parts[1])
        return f"room:{room_id}" if room_id > 0 else None
    lo, hi = (int(part) for part in parts[1:3])
    if lo <= 0 or hi <= 0 or lo == hi:
        return None
    return f"dm:{min(lo, hi)}:{max(lo, hi)}"


def _isoformat(value: datetime.datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value.isoformat()


async def _unauthorized(ws: WebSocket) -> None:
    await ws.send_json({"type": "error", "message": "Недействительный токен"})
    await ws.close(code=4001)


async def _error(ws: WebSocket, message: str, target: Optional[str] = None) -> None:
    payload = {"type": "error", "message": message}
    if target is not None:
        payload["target"] = target
    await ws.send_json(payload)


async def handle(ws: WebSocket) -> None:
    token = (ws.query_params.get("token") or "").strip()
    await ws.accept()
    user_id = decode_access_token(token)
    if user_id is None:
        await _unauthorized(ws)
        return
    state = WsState(user_id, ws)
    try:
        async with AsyncSessionLocal() as s:
            user = await s.get(User, user_id)
            if user is None:
                await _unauthorized(ws)
                return
            state.login = user.login
        await manager.connect(user_id, ws)
        await ws.send_json(
            {"type": "hello", "user_id": user_id, "login": state.login}
        )
        await _loop(state)
    except WebSocketDisconnect:
        pass
    finally:
        await manager.disconnect(user_id, ws)
        for target in list(state.targets):
            await manager.unsubscribe(target, user_id)
            await manager.broadcast(target, {"type": "leave", "target": target, "user_id": user_id})
            await manager.broadcast(target, await manager.online_payload(target))


async def _loop(state: WsState) -> None:
    ws = state.ws
    while True:
        try:
            raw = await ws.receive_json()
        except WebSocketDisconnect:
            raise
        except (TypeError, ValueError):
            await _error(ws, "Некорректный JSON")
            continue
        if not isinstance(raw, dict):
            continue
        mtype = raw.get("type")
        if mtype == "join":
            await _join(state, raw)
        elif mtype == "history":
            await _history_request(state, raw)
        elif mtype == "chat":
            await _chat(state, raw)
        elif mtype == "leave_target":
            await _leave_target(state, raw)
        # Неизвестные типы игнорируем.


async def _join(state: WsState, raw: dict) -> None:
    raw_target = str(raw.get("target") or "")
    target = _normalize_target(raw_target)
    if target is None:
        await _error(state.ws, "Некорректный target", raw_target)
        return

    if target.startswith("room:"):
        room_id = int(target.split(":")[1])
        async with AsyncSessionLocal() as s:
            room = await s.get(Room, room_id)
        if room is None:
            await _error(state.ws, "Комната не найдена", target)
            return
    else:
        _, lo, hi = target.split(":")
        lo_id, hi_id = int(lo), int(hi)
        if state.user_id not in (lo_id, hi_id):
            await _error(state.ws, "Нет доступа", target)
            return
        async with AsyncSessionLocal() as s:
            user_ids = (
                await s.scalars(select(User.id).where(User.id.in_((lo_id, hi_id))))
            ).all()
            if len(user_ids) != 2:
                # A deleted partner's messages remain readable as "Тень Тумы".
                has_history = await s.scalar(
                    select(Message.id).where(Message.chat_target == target).limit(1)
                )
                if has_history is None:
                    await _error(state.ws, "Пользователь не найден", target)
                    return

    if target in state.targets:
        return
    state.targets.add(target)
    await manager.subscribe(target, state.user_id, state.ws)
    history, has_more = await _history_page(target)
    await state.ws.send_json(
        {"type": "history", "target": target, "messages": history, "has_more": has_more}
    )
    await manager.broadcast(target, {"type": "join", "target": target, "user_id": state.user_id})
    await manager.broadcast(target, await manager.online_payload(target))


async def _history_request(state: WsState, raw: dict) -> None:
    raw_target = str(raw.get("target") or "")
    target = _normalize_target(raw_target)
    if target is None or target not in state.targets:
        await _error(state.ws, "Нет доступа к истории", raw_target)
        return
    try:
        before = int(raw["before"]) if raw.get("before") is not None else None
        limit = int(raw.get("limit", HISTORY_LIMIT))
    except (TypeError, ValueError):
        await _error(state.ws, "Некорректные параметры истории", target)
        return
    if before is not None and before <= 0:
        await _error(state.ws, "Некорректные параметры истории", target)
        return
    limit = min(max(limit, 1), MAX_HISTORY_PAGE)
    history, has_more = await _history_page(target, limit=limit, before=before)
    await state.ws.send_json(
        {"type": "history", "target": target, "messages": history, "has_more": has_more}
    )


async def _chat(state: WsState, raw: dict) -> None:
    raw_target = str(raw.get("target") or "")
    target = _normalize_target(raw_target)
    if target is None or target not in state.targets:
        return
    text_value = raw.get("text")
    if not isinstance(text_value, str):
        return
    text = text_value.strip()
    if not text:
        return
    async with AsyncSessionLocal() as s:
        if await s.get(User, state.user_id) is None:
            await state.ws.close(code=4001)
            return
        if target.startswith("room:"):
            room_id = int(target.split(":")[1])
            if await s.get(Room, room_id) is None:
                await _error(state.ws, "Комната не найдена", target)
                return
        msg = Message(chat_target=target, from_id=state.user_id, text=text)
        s.add(msg)
        await s.flush()
        await s.commit()
        msg_id = msg.id
        created = msg.created_at
    payload = {
        "type": "chat",
        "target": target,
        "id": msg_id,
        "from_id": state.user_id,
        "from_login": state.login,
        "text": text,
        "time": _isoformat(created),
        "edited_at": None,
        "is_edited": False,
    }
    await manager.broadcast(target, payload)


async def _leave_target(state: WsState, raw: dict) -> None:
    target = _normalize_target(str(raw.get("target") or ""))
    if target is None or target not in state.targets:
        return
    state.targets.discard(target)
    await manager.unsubscribe(target, state.user_id)
    await manager.broadcast(target, {"type": "leave", "target": target, "user_id": state.user_id})
    await manager.broadcast(target, await manager.online_payload(target))


async def _history_page(
    target: str, limit: int = HISTORY_LIMIT, before: Optional[int] = None
) -> tuple[list[dict], bool]:
    limit = min(max(limit, 1), MAX_HISTORY_PAGE)
    async with AsyncSessionLocal() as s:
        query = select(Message).where(Message.chat_target == target)
        if before is not None:
            query = query.where(Message.id < before)
        rows = list(
            (
                await s.scalars(query.order_by(Message.id.desc()).limit(limit + 1))
            ).all()
        )
        has_more = len(rows) > limit
        rows = rows[:limit]
        ids = {m.from_id for m in rows if m.from_id is not None}
        users: dict[int, str] = {}
        if ids:
            user_rows = await s.execute(
                select(User.id, User.login).where(User.id.in_(ids))
            )
            users = {uid: login for uid, login in user_rows.all()}
    rows.reverse()
    return [
        {
            "id": m.id,
            "from_id": m.from_id,
            "from_login": (
                users.get(m.from_id, "")
                if m.from_id is not None
                else "Тень Тумы"
            ),
            "text": m.text,
            "time": _isoformat(m.created_at),
            "edited_at": _isoformat(m.edited_at) if m.edited_at is not None else None,
            "is_edited": m.edited_at is not None,
        }
        for m in rows
    ], has_more


async def _history(
    target: str, limit: int = HISTORY_LIMIT, before: Optional[int] = None
) -> list[dict]:
    """Совместимый помощник для получения списка сообщений без has_more."""
    messages, _ = await _history_page(target, limit=limit, before=before)
    return messages

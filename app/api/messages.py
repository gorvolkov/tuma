import datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.chat import manager
from app.db import get_db
from app.models import Message, MessageReaction, User

router = APIRouter()

REACTION_EMOJIS = frozenset({"🖤", "❤️", "✨", "🔥", "🌙", "⚡"})


class UpdateMessageRequest(BaseModel):
    text: str = Field(..., max_length=2000)


class ReactionRequest(BaseModel):
    emoji: str = Field(..., min_length=1, max_length=16)


async def _reaction_summary(
    db: AsyncSession, message_id: int
) -> list[dict[str, object]]:
    rows = (
        await db.execute(
            select(MessageReaction.emoji, MessageReaction.user_id)
            .where(MessageReaction.message_id == message_id)
            .order_by(MessageReaction.emoji, MessageReaction.user_id)
        )
    ).all()
    grouped: dict[str, list[int]] = {}
    for emoji, user_id in rows:
        grouped.setdefault(emoji, []).append(user_id)
    return [
        {"emoji": emoji, "count": len(user_ids), "user_ids": user_ids}
        for emoji, user_ids in grouped.items()
    ]


def _isoformat(value: datetime.datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value.isoformat()


def _update_payload(message: Message) -> dict[str, object]:
    return {
        "message_id": message.id,
        "target": message.chat_target,
        "text": message.text,
        "edited_at": _isoformat(message.edited_at) if message.edited_at is not None else None,
        "is_edited": message.edited_at is not None,
    }


@router.patch("/{message_id}")
async def update_message(
    message_id: int,
    body: UpdateMessageRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    message = await db.get(Message, message_id)
    if message is None:
        raise HTTPException(status_code=404, detail="Сообщение не найдено")
    if message.from_id != user.id:
        raise HTTPException(status_code=403, detail="Можно редактировать только своё сообщение")
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Текст сообщения не может быть пустым")
    message.text = text
    message.edited_at = datetime.datetime.now(datetime.timezone.utc)
    await db.commit()
    payload = _update_payload(message)
    await manager.broadcast(
        message.chat_target, {"type": "message_updated", **payload}
    )
    return payload


@router.post("/{message_id}/reactions")
async def toggle_reaction(
    message_id: int,
    body: ReactionRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    message = await db.get(Message, message_id)
    if message is None:
        raise HTTPException(status_code=404, detail="Сообщение не найдено")
    if message.chat_target.startswith("dm:"):
        try:
            _, lo, hi = message.chat_target.split(":")
            participant_ids = {int(lo), int(hi)}
        except (ValueError, IndexError):
            participant_ids = set()
        if user.id not in participant_ids:
            raise HTTPException(status_code=403, detail="Нет доступа к диалогу")
    emoji = body.emoji.strip()
    if emoji not in REACTION_EMOJIS:
        raise HTTPException(status_code=400, detail="Неподдерживаемая реакция")
    existing = await db.scalar(
        select(MessageReaction).where(
            MessageReaction.message_id == message_id,
            MessageReaction.user_id == user.id,
            MessageReaction.emoji == emoji,
        )
    )
    active = existing is None
    if existing is None:
        db.add(
            MessageReaction(
                message_id=message_id, user_id=user.id, emoji=emoji
            )
        )
    else:
        await db.delete(existing)
    await db.commit()
    payload: dict[str, object] = {
        "message_id": message_id,
        "target": message.chat_target,
        "reactions": await _reaction_summary(db, message_id),
    }
    await manager.broadcast(
        message.chat_target, {"type": "reaction_updated", **payload}
    )
    return {**payload, "active": active}


@router.delete("/{message_id}", status_code=204)
async def delete_message(
    message_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    message = await db.get(Message, message_id)
    if message is None:
        raise HTTPException(status_code=404, detail="Сообщение не найдено")
    if message.from_id != user.id:
        raise HTTPException(status_code=403, detail="Можно удалить только своё сообщение")
    target = message.chat_target
    await db.delete(message)
    await db.commit()
    await manager.broadcast(
        target,
        {"type": "message_deleted", "message_id": message_id, "target": target},
    )
    return Response(status_code=204)

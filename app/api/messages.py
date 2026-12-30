import datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.chat import manager
from app.db import get_db
from app.models import Message, User

router = APIRouter()


class UpdateMessageRequest(BaseModel):
    text: str = Field(..., max_length=2000)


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

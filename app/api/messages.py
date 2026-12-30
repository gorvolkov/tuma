from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.chat import manager
from app.db import get_db
from app.models import Message, User

router = APIRouter()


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

import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.chat import manager
from app.db import get_db
from app.models import Message, Room, User

router = APIRouter()

ROOM_NAME_RE = re.compile(r"^[A-Za-zА-Яа-яЁё0-9 _\-]{1,64}$")


class RoomDto(BaseModel):
    id: int
    name: str
    owner_id: Optional[int] = None

    model_config = {"from_attributes": True}


class CreateRoomRequest(BaseModel):
    name: str = Field(..., max_length=64)


@router.get("", response_model=list[RoomDto])
async def list_rooms(db: AsyncSession = Depends(get_db)):
    rooms = await db.scalars(select(Room).order_by(Room.id))
    return [RoomDto.model_validate(r) for r in rooms]


@router.post("", response_model=RoomDto)
async def create_room(body: CreateRoomRequest, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    name = body.name.strip()
    if not ROOM_NAME_RE.match(name):
        raise HTTPException(status_code=400, detail="Некорректное имя комнаты")
    existing = await db.scalar(select(Room).where(Room.name == name))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Комната с таким именем уже существует")
    room = Room(name=name, owner_id=user.id)
    db.add(room)
    await db.flush()
    return RoomDto.model_validate(room)


@router.delete("/{room_id}", status_code=204)
async def delete_room(
    room_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    room = await db.get(Room, room_id)
    if room is None:
        raise HTTPException(status_code=404, detail="Комната не найдена")
    if room.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Только создатель может удалить комнату")
    target = f"room:{room_id}"
    await db.execute(delete(Message).where(Message.chat_target == target))
    await db.delete(room)
    await db.commit()
    await manager.remove_target(target)
    await manager.broadcast_all(
        {"type": "room_deleted", "room_id": room_id, "target": target}
    )
    return Response(status_code=204)

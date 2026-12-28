import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.db import get_db
from app.models import Room, User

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

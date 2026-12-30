import datetime
import secrets
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.db import get_db
from app.models import Invite, User

router = APIRouter()


class InviteDto(BaseModel):
    id: int
    code: str
    created_by: Optional[int]
    used_by: Optional[int]
    expires_at: datetime.datetime
    created_at: datetime.datetime
    status: str


class InviteCreatedDto(InviteDto):
    url: str


async def get_admin_user(user: User = Depends(get_current_user)) -> User:
    if user.id != 1:
        raise HTTPException(status_code=403, detail="Только администратор может управлять инвайтами")
    return user


def _as_utc(value: datetime.datetime) -> datetime.datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc)


def _invite_status(invite: Invite, now: datetime.datetime) -> str:
    if invite.used_by is not None:
        return "used"
    if _as_utc(invite.expires_at) <= now:
        return "expired"
    return "active"


def _invite_data(invite: Invite, now: datetime.datetime) -> dict:
    return {
        "id": invite.id,
        "code": invite.code,
        "created_by": invite.created_by,
        "used_by": invite.used_by,
        "expires_at": invite.expires_at,
        "created_at": invite.created_at,
        "status": _invite_status(invite, now),
    }


async def _generate_code(db: AsyncSession) -> str:
    while True:
        code = secrets.token_urlsafe(32)
        existing = await db.scalar(select(Invite.id).where(Invite.code == code))
        if existing is None:
            return code


@router.post("", response_model=InviteCreatedDto)
async def create_invite(
    admin: User = Depends(get_admin_user), db: AsyncSession = Depends(get_db)
):
    now = datetime.datetime.now(datetime.timezone.utc)
    invite = Invite(
        code=await _generate_code(db),
        created_by=admin.id,
        expires_at=now + datetime.timedelta(hours=72),
        created_at=now,
    )
    db.add(invite)
    await db.flush()
    return InviteCreatedDto(**_invite_data(invite, now), url=f"/?invite={invite.code}")


@router.get("", response_model=list[InviteDto])
async def list_invites(
    admin: User = Depends(get_admin_user), db: AsyncSession = Depends(get_db)
):
    now = datetime.datetime.now(datetime.timezone.utc)
    invites = await db.scalars(select(Invite).order_by(Invite.id))
    return [InviteDto(**_invite_data(invite, now)) for invite in invites]


@router.delete("/{invite_id}", status_code=204)
async def delete_invite(
    invite_id: int,
    admin: User = Depends(get_admin_user),
    db: AsyncSession = Depends(get_db),
):
    invite = await db.get(Invite, invite_id)
    if invite is None:
        raise HTTPException(status_code=404, detail="Инвайт не найден")
    if invite.used_by is not None:
        raise HTTPException(status_code=409, detail="Использованный инвайт нельзя отозвать")
    await db.delete(invite)
    await db.flush()
    return Response(status_code=204)

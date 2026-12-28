from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.db import get_db
from app.models import Message, User

router = APIRouter()


def dm_key(a: int, b: int) -> str:
    lo, hi = sorted((a, b))
    return f"dm:{lo}:{hi}"


def dm_partner(key: str, me: int):
    try:
        lo, hi = (int(x) for x in key.split(":")[1:3])
    except (ValueError, IndexError):
        return None
    if lo == me:
        return hi
    if hi == me:
        return lo
    return None


@router.get("", response_model=list[dict])
async def list_dialogs(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    me = user.id
    targets = await db.scalars(
        select(Message.chat_target)
        .where(Message.chat_target.like("dm:%"))
        .distinct()
    )
    partner_ids = set()
    for key in targets:
        p = dm_partner(key, me)
        if p is not None and p != me:
            partner_ids.add(p)
    out = []
    for pid in sorted(partner_ids):
        p = await db.get(User, pid)
        if p is None:
            continue
        key = dm_key(me, pid)
        last = await db.scalar(
            select(Message.created_at)
            .where(Message.chat_target == key)
            .order_by(Message.id.desc())
            .limit(1)
        )
        out.append({
            "partner_id": pid,
            "partner_login": p.login,
            "partner_display": p.display_name,
            "last_message_at": last.isoformat() if last else None,
        })
    return out

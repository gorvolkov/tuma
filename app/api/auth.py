import datetime
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.chat import manager
from app.config import settings
from app.db import get_db
from app.models import Invite, User
from app.rate_limit import limit_auth_requests

router = APIRouter()
security = HTTPBearer(auto_error=False)

LOGIN_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


class RegisterRequest(BaseModel):
    login: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=6, max_length=128)
    invite_code: Optional[str] = Field(None, max_length=128)


class LoginRequest(BaseModel):
    login: str
    password: str


class DeleteAccountRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=128)


class UserDto(BaseModel):
    id: int
    login: str
    created_at: datetime.datetime

    model_config = {"from_attributes": True}


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserDto


async def _unauthorized(detail: str = "Не авторизован") -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def _as_utc(value: datetime.datetime) -> datetime.datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc)


async def get_current_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    if creds is None or creds.scheme.lower() != "bearer":
        raise await _unauthorized()
    user_id = decode_access_token(creds.credentials)
    if user_id is None:
        raise await _unauthorized("Недействительный токен")
    user = await db.get(User, user_id)
    if user is None:
        raise await _unauthorized("Недействительный токен")
    return user


@router.post("/register", response_model=AuthResponse)
async def register(
    body: RegisterRequest,
    _: None = Depends(limit_auth_requests),
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    login = body.login.strip()
    if not LOGIN_RE.match(login):
        raise HTTPException(status_code=400, detail="Логин: 3–32 символа, буквы, цифры, _ . -")
    existing = await db.scalar(select(User).where(User.login == login))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Логин уже занят")

    now = datetime.datetime.now(datetime.timezone.utc)
    user_count = await db.scalar(select(func.count(User.id))) or 0
    if user_count >= settings.max_users:
        raise HTTPException(status_code=403, detail="Достигнут лимит пользователей")

    invite = None
    if user_count > 0:
        code = (body.invite_code or "").strip()
        if not code:
            raise HTTPException(status_code=400, detail="Требуется код приглашения")
        invite = await db.scalar(select(Invite).where(Invite.code == code))
        if invite is None:
            raise HTTPException(status_code=400, detail="Недействительный код приглашения")
        if invite.used_by is not None:
            raise HTTPException(status_code=400, detail="Код приглашения уже использован")
        if _as_utc(invite.expires_at) <= now:
            raise HTTPException(status_code=400, detail="Срок действия кода приглашения истёк")

    user = User(login=login, password_hash=hash_password(body.password))
    if user_count == 0:
        user.id = 1
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        raise HTTPException(status_code=409, detail="Логин уже занят")

    if invite is not None:
        result = await db.execute(
            update(Invite)
            .where(
                Invite.id == invite.id,
                Invite.used_by.is_(None),
                Invite.expires_at > now,
            )
            .values(used_by=user.id)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            raise HTTPException(status_code=400, detail="Код приглашения больше недоступен")

    token = create_access_token(user.id)
    return AuthResponse(access_token=token, user=UserDto.model_validate(user))


@router.post("/login", response_model=AuthResponse)
async def login(
    body: LoginRequest,
    _: None = Depends(limit_auth_requests),
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    user = await db.scalar(select(User).where(User.login == body.login.strip()))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")
    token = create_access_token(user.id)
    return AuthResponse(access_token=token, user=UserDto.model_validate(user))


@router.get("/me", response_model=UserDto)
async def me(user: User = Depends(get_current_user)) -> UserDto:
    return UserDto.model_validate(user)


@router.delete("/account", status_code=204)
async def delete_account(
    body: DeleteAccountRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    if user.id == 1:
        raise HTTPException(status_code=403, detail="Аккаунт суперпользователя нельзя удалить")
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=400, detail="Неверный пароль")
    user_id = user.id
    # Used invites must not become reusable after their owner is deleted.
    await db.execute(
        delete(Invite).where(
            or_(Invite.created_by == user_id, Invite.used_by == user_id)
        )
    )
    await db.delete(user)
    await db.commit()
    await manager.broadcast_all(
        {"type": "user_deleted", "user_id": user_id}, exclude=user_id
    )
    await manager.close_user(user_id)
    return Response(status_code=204)

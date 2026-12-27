import datetime
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.db import get_db
from app.models import User

router = APIRouter()
security = HTTPBearer(auto_error=False)

LOGIN_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


class RegisterRequest(BaseModel):
    login: str = Field(..., min_length=3, max_length=32)
    password: str = Field(..., min_length=6, max_length=128)
    display_name: Optional[str] = Field(None, max_length=64)


class LoginRequest(BaseModel):
    login: str
    password: str


class UserDto(BaseModel):
    id: int
    login: str
    display_name: str
    created_at: datetime.datetime

    model_config = {"from_attributes": True}


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserDto


async def _unauthorized(detail: str = "Не авторизован") -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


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
async def register(body: RegisterRequest, db: AsyncSession = Depends(get_db)):
    login = body.login.strip()
    if not LOGIN_RE.match(login):
        raise HTTPException(status_code=400, detail="Логин: 3–32 символа, буквы, цифры, _ . -")
    existing = await db.scalar(select(User).where(User.login == login))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Логин уже занят")
    display_name = (body.display_name or "").strip() or login
    user = User(login=login, display_name=display_name, password_hash=hash_password(body.password))
    db.add(user)
    await db.flush()
    token = create_access_token(user.id)
    return AuthResponse(access_token=token, user=UserDto.model_validate(user))


@router.post("/login", response_model=AuthResponse)
async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)):
    user = await db.scalar(select(User).where(User.login == body.login.strip()))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")
    token = create_access_token(user.id)
    return AuthResponse(access_token=token, user=UserDto.model_validate(user))


@router.get("/me", response_model=UserDto)
async def me(user: User = Depends(get_current_user)):
    return UserDto.model_validate(user)

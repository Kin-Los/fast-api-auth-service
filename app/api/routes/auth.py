from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi_limiter.depends import RateLimiter

from app.db.session import get_session
from app.db.models.user import User
from app.schemas.auth import RegisterRequest, RegisterResponse
from app.core.security import (
    hash_password,
    create_email_verify_token,
    decode_and_validate,
)
from app.core.config import settings
from app.services.mailer import send_verification_email

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=RegisterResponse,
    dependencies=[Depends(RateLimiter(times=5, seconds=60))],
)
async def register(payload: RegisterRequest, session: AsyncSession = Depends(get_session)):
    email_norm = payload.email.lower()

    # Уже существует?
    exists = await session.execute(select(User).where(User.email == email_norm))
    if exists.scalar_one_or_none() is not None:
        raise HTTPException(status_code=400, detail="Email already registered")

    # Создаём пользователя
    user = User(
        email=email_norm,
        password_hash=hash_password(payload.password),
        is_active=True,
        is_verified=False,
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=400, detail="Email already registered")

    # Генерируем токен для верификации
    token = create_email_verify_token(user_id=user.id, email=email_norm)
    verify_link = f"{settings.API_BASE_URL}/auth/verify?token={token}"

    # Шлём письмо через MailHog
    await send_verification_email(to=email_norm, verify_link=verify_link)

    return RegisterResponse()


@router.get("/verify", status_code=status.HTTP_200_OK)
async def verify_email(
        token: str = Query(..., description="Verification JWT token from email link"),
        session: AsyncSession = Depends(get_session),
):
    try:
        data = decode_and_validate(token, expected_type="email_verify")
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid or expired token")

    user_id = int(data["sub"])
    email_in_token = (data.get("email") or "").lower()

    dbres = await session.execute(select(User).where(User.id == user_id))
    user = dbres.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    if user.email != email_in_token:
        # защита от подмены email в токене
        raise HTTPException(status_code=400, detail="Token does not match user")

    if not user.is_active:
        raise HTTPException(status_code=400, detail="User is inactive")

    if user.is_verified:
        return {"message": "Email already verified"}

    user.is_verified = True
    await session.commit()
    return {"message": "Email verified"}

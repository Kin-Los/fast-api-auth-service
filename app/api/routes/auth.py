from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi_limiter.depends import RateLimiter

from app.db.session import get_session
from app.db.models.user import User
from app.schemas.auth import (
    RegisterRequest,
    RegisterResponse,
    LoginRequest,
    TokenPair,
    RefreshRequest,
    LogoutRequest,
    PasswordResetRequest,
    PasswordResetConfirm,
)
from app.core.security import (
    hash_password,
    verify_password,
    create_email_verify_token,
    create_access_token,
    create_refresh_token,
    decode_and_validate,
    is_jti_blacklisted,
    blacklist_jti,
    create_password_reset_token,
)
from app.core.config import settings
from app.services.mailer import send_verification_email, send_password_reset_email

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
    if (existing := exists.scalar_one_or_none()) is not None:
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
        # гонка: уникальный индекс на email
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
        raise HTTPException(status_code=400, detail="Token does not match user")

    if not user.is_active:
        raise HTTPException(status_code=400, detail="User is inactive")

    if user.is_verified:
        return {"message": "Email already verified"}

    user.is_verified = True
    await session.commit()
    return {"message": "Email verified"}


@router.post(
    "/login",
    response_model=TokenPair,
    dependencies=[Depends(RateLimiter(times=10, seconds=60))],
)
async def login(payload: LoginRequest, session: AsyncSession = Depends(get_session)):
    email_norm = payload.email.lower()

    res = await session.execute(select(User).where(User.email == email_norm))
    user = res.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    if not user.is_active:
        raise HTTPException(status_code=403, detail="User is inactive")

    if not user.is_verified:
        raise HTTPException(status_code=403, detail="Email not verified")

    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    access = create_access_token(user_id=user.id, email=user.email)
    refresh = create_refresh_token(user_id=user.id)
    return TokenPair(access_token=access, refresh_token=refresh)


@router.post(
    "/refresh",
    response_model=TokenPair,
    dependencies=[Depends(RateLimiter(times=10, seconds=60))],  # 10/мин/IP
)
async def refresh_tokens(body: RefreshRequest, session: AsyncSession = Depends(get_session)):
    # 1) Декодируем refresh и проверяем тип
    try:
        data = decode_and_validate(body.refresh_token, expected_type="refresh")
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    jti = data.get("jti")
    exp = data.get("exp")
    user_id = int(data.get("sub", 0))

    if not jti or not exp or not user_id:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    # 2) Проверяем, не в blacklist ли jti
    if await is_jti_blacklisted(jti):
        raise HTTPException(status_code=401, detail="Token revoked")

    # 3) Проверяем пользователя активного и верифицированного
    res = await session.execute(select(User).where(User.id == user_id))
    user = res.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(status_code=403, detail="User is inactive")
    if not user.is_verified:
        raise HTTPException(status_code=403, detail="Email not verified")

    # 4) Ротация: сразу инвалидируем использованный refresh
    await blacklist_jti(jti, exp_ts=exp)

    # 5) Выдаём новую пару
    access = create_access_token(user_id=user.id, email=user.email)
    new_refresh = create_refresh_token(user_id=user.id)
    return TokenPair(access_token=access, refresh_token=new_refresh)


@router.post(
    "/logout",
    status_code=status.HTTP_200_OK,
)
async def logout(body: LogoutRequest):
    try:
        data = decode_and_validate(body.refresh_token, expected_type="refresh")
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    jti = data.get("jti")
    exp = data.get("exp")
    if not jti or not exp:
        raise HTTPException(status_code=401, detail="Invalid token payload")

    await blacklist_jti(jti, exp_ts=exp)
    return {"message": "Logged out"}


@router.post(
    "/reset/request",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(RateLimiter(times=5, seconds=60))],
)
async def password_reset_request(
        payload: PasswordResetRequest,
        session: AsyncSession = Depends(get_session),
):
    email_norm = payload.email.lower()

    res = await session.execute(select(User).where(User.email == email_norm))
    user = res.scalar_one_or_none()

    if user and user.is_active:
        # генерируем токен и отправляем письмо
        token = create_password_reset_token(user_id=user.id, email=email_norm)
        reset_link = f"{settings.API_BASE_URL}/auth/reset/confirm?token={token}"
        await send_password_reset_email(to=email_norm, reset_link=reset_link)

    return {"message": "If the email exists, a reset link has been sent."}


@router.post(
    "/reset/confirm",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(RateLimiter(times=10, seconds=60))],
)
async def password_reset_confirm(
        body: PasswordResetConfirm,
        session: AsyncSession = Depends(get_session),
):
    # 1) валидируем токен
    try:
        data = decode_and_validate(body.token, expected_type="password_reset")
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid or expired token")

    jti = data.get("jti")
    exp = data.get("exp")
    user_id = int(data.get("sub", 0))
    email_in_token = (data.get("email") or "").lower()
    if not jti or not exp or not user_id or not email_in_token:
        raise HTTPException(status_code=400, detail="Invalid token payload")

    # 2) не был ли токен уже использован
    if await is_jti_blacklisted(jti):
        raise HTTPException(status_code=400, detail="Token already used or revoked")

    # 3) находим пользователя
    res = await session.execute(select(User).where(User.id == user_id))
    user = res.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.email != email_in_token:
        raise HTTPException(status_code=400, detail="Token does not match user")
    if not user.is_active:
        raise HTTPException(status_code=400, detail="User is inactive")

    # 4) обновляем пароль
    user.password_hash = hash_password(body.new_password)
    await session.commit()

    # 5) одноразовость токена сброса — помещаем jti в blacklist до exp
    await blacklist_jti(jti, exp_ts=exp)

    return {"message": "Password has been reset successfully"}

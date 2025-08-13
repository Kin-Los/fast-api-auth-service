from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import jwt
from passlib.context import CryptContext

from app.core.config import settings
from app.core.redis_client import get_redis

# -------- Redis blacklist (by jti) --------
BLACKLIST_PREFIX = "bl:jti:"

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


# -------- Password hashing --------
def hash_password(plain_password: str) -> str:
    return pwd_context.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    return pwd_context.verify(plain_password, password_hash)


# -------- JWT helpers --------
def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _expire_in(minutes: int = 15) -> datetime:
    return _now_utc() + timedelta(minutes=minutes)


def _expire_days(days: int) -> datetime:
    return _now_utc() + timedelta(days=days)


def _encode(payload: Dict[str, Any]) -> str:
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALG)


def _decode(token: str) -> Dict[str, Any]:
    return jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALG])


def _base_payload(subject: str | int, token_type: str, exp: datetime, extra: Optional[Dict[str, Any]] = None) -> Dict[
    str, Any]:
    now = _now_utc()
    payload: Dict[str, Any] = {
        "sub": str(subject),  # user id
        "type": token_type,  # access|refresh|email_verify|password_reset
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    if extra:
        payload.update(extra)
    return payload


def create_access_token(user_id: int, email: str) -> str:
    payload = _base_payload(
        subject=user_id,
        token_type="access",
        exp=_expire_in(settings.ACCESS_TTL_MIN),
        extra={"email": email},
    )
    return _encode(payload)


def create_refresh_token(user_id: int) -> str:
    payload = _base_payload(
        subject=user_id,
        token_type="refresh",
        exp=_expire_days(settings.REFRESH_TTL_DAYS),
    )
    return _encode(payload)


def create_email_verify_token(user_id: int, email: str) -> str:
    payload = _base_payload(
        subject=user_id,
        token_type="email_verify",
        exp=_expire_in(settings.EMAIL_TOKEN_TTL_MIN),
        extra={"email": email},
    )
    return _encode(payload)


def create_password_reset_token(user_id: int, email: str) -> str:
    payload = _base_payload(
        subject=user_id,
        token_type="password_reset",
        exp=_expire_in(settings.EMAIL_TOKEN_TTL_MIN),
        extra={"email": email},
    )
    return _encode(payload)


def decode_and_validate(token: str, expected_type: str | None = None) -> Dict[str, Any]:
    """
    Decode JWT and (optionally) ensure expected type.
    Raises jwt.InvalidTokenError on failure.
    """
    data = _decode(token)
    if expected_type and data.get("type") != expected_type:
        raise jwt.InvalidTokenError("Unexpected token type")
    return data


async def blacklist_jti(jti: str, exp_ts: int) -> None:
    """
    Stores jti in Redis until token expiration time.
    """
    ttl = exp_ts - int(_now_utc().timestamp())
    if ttl <= 0:
        return
    redis = get_redis()
    await redis.setex(f"{BLACKLIST_PREFIX}{jti}", ttl, "1")


async def is_jti_blacklisted(jti: str) -> bool:
    redis = get_redis()
    return (await redis.exists(f"{BLACKLIST_PREFIX}{jti}")) == 1

import pytest
from sqlalchemy import select

from app.db.models.user import User
from app.core.security import (
    create_email_verify_token,
    create_password_reset_token,
)

# Помечаем все тесты как асинхронные
pytestmark = pytest.mark.asyncio


async def test_full_flow_register_verify_login_me_refresh_logout_reset(client, db_session, monkeypatch):
    # ---- мок почты (ничего не отправляем) ----
    sent = {"verify": None, "reset": None}

    async def fake_send_verification_email(to: str, verify_link: str):
        sent["verify"] = (to, verify_link)

    async def fake_send_password_reset_email(to: str, reset_link: str):
        sent["reset"] = (to, reset_link)

    monkeypatch.setattr("app.services.mailer.send_verification_email", fake_send_verification_email)
    monkeypatch.setattr("app.services.mailer.send_password_reset_email", fake_send_password_reset_email)

    email = "test@example.com"
    password = "Passw0rd123"

    # ---- register ----
    r = await client.post("/auth/register", json={"email": email, "password": password})
    assert r.status_code == 201, r.text

    # пользователь появился
    res = await db_session.execute(select(User).where(User.email == email))
    user = res.scalar_one()
    assert user.is_verified is False

    # ---- verify (генерируем валидный токен напрямую) ----
    token_verify = create_email_verify_token(user_id=user.id, email=email)
    r = await client.get("/auth/verify", params={"token": token_verify})
    assert r.status_code == 200, r.text

    # обновили флаг верификации
    await db_session.refresh(user)
    assert user.is_verified is True

    # ---- login ----
    r = await client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    body = r.json()
    access = body["access_token"]
    refresh = body["refresh_token"]

    # ---- /me с access ----
    r = await client.get("/me", headers={"Authorization": f"Bearer {access}"})
    assert r.status_code == 200, r.text
    me = r.json()
    assert me["email"] == email
    assert me["is_verified"] is True

    # ---- refresh (ротация) ----
    r = await client.post("/auth/refresh", json={"refresh_token": refresh})
    assert r.status_code == 200, r.text
    body2 = r.json()
    new_access, new_refresh = body2["access_token"], body2["refresh_token"]

    # старый refresh использовать нельзя
    r = await client.post("/auth/refresh", json={"refresh_token": refresh})
    assert r.status_code == 401

    # новый access работает
    r = await client.get("/me", headers={"Authorization": f"Bearer {new_access}"})
    assert r.status_code == 200

    # ---- logout по новому refresh ----
    r = await client.post("/auth/logout", json={"refresh_token": new_refresh})
    assert r.status_code == 200

    # этот refresh теперь невалиден
    r = await client.post("/auth/refresh", json={"refresh_token": new_refresh})
    assert r.status_code == 401

    # ---- password reset ----
    # request: 200 всегда, письмо «отправлено»
    r = await client.post("/auth/reset/request", json={"email": email})
    assert r.status_code == 200

    # confirm: токен сгенерим напрямую и сменим пароль
    reset_token = create_password_reset_token(user_id=user.id, email=email)
    new_password = "NewPassw0rd123"
    r = await client.post("/auth/reset/confirm", json={"token": reset_token, "new_password": new_password})
    assert r.status_code == 200, r.text

    # ---- login новым паролем ----
    r = await client.post("/auth/login", json={"email": email, "password": new_password})
    assert r.status_code == 200, r.text

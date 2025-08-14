# FastAPI Auth — тестовое задание

Сервис аутентификации на FastAPI: регистрация, подтверждение email (MailHog), вход/обновление/выход (JWT access/refresh
с ротацией), восстановление пароля, Redis‑blacklist, rate limiting, Alembic‑миграции, Docker Compose, pytest‑тесты.

## Ключевые возможности

- Регистрация пользователя с валидацией email и хешированием пароля (bcrypt).
- Письма: подтверждение email и сброс пароля (MailHog).
- JWT: access (короткий TTL) + refresh (длинный TTL, **one‑time ротация**), типы `email_verify` и `password_reset`.
- Logout/refresh с инвалидацией refresh по `jti` в Redis.
- Rate limiting на чувствительных эндпоинтах.
- Alembic миграции, автопрогон при старте контейнера.
- Юнит/интеграционные тесты на httpx/pytest‑asyncio (сквозной сценарий).

## Стек

- Python 3.12, FastAPI, Pydantic v2
- SQLAlchemy 2.0 (async) + asyncpg
- Alembic
- PostgreSQL, Redis
- MailHog (SMTP/UI)
- Docker + docker-compose
- Poetry
- pytest, httpx, pytest-asyncio

---

## Быстрый старт (Docker)

```bash
cp .env.example .env
docker compose up --build
# API:       http://localhost:8000
# Swagger:   http://localhost:8000/docs
# ReDoc:     http://localhost:8000/redoc
# MailHog:   http://localhost:8025
```

При старте контейнера `api` автоматически выполняется `alembic upgrade head` (с ретраями, пока БД не готова).

### Остановка/перезапуск

```bash
docker compose down -v
docker compose up --build
```

---



> Для локального прогона Alembic вне Docker можно переопределять `DATABASE_URL` на `localhost`:  
> `DATABASE_URL=postgresql+asyncpg://authuser:authpass@localhost:5432/authdb alembic upgrade head`

См. файл `.env.example` (прилагается) — можно просто скопировать в `.env`.

---

## Эндпоинты (REST)

Базовый URL: `http://localhost:8000`

### Check

- `GET /check` → `{"status":"ok"}`

### Регистрация и подтверждение email

- `POST /auth/register` — тело: `{ "email": "...", "password": "..." }`  
  Условия к паролю: ≥8 символов, минимум одна буква и одна цифра. Письмо уходит в MailHog.
- `GET /auth/verify?token=...` — подтверждает почту.

Пример:

```bash
curl -X POST http://localhost:8000/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"test@example.com","password":"Passw0rd123"}'
# затем открыть http://localhost:8025 и перейти по ссылке из письма
```

### Аутентификация и токены

- `POST /auth/login` — тело: `{ "email": "...", "password": "..." }`  
  Ответ: `{ "token_type": "bearer", "access_token": "...", "refresh_token": "..." }`
- `POST /auth/refresh` — тело: `{ "refresh_token": "..." }`  
  Выдаёт **новую** пару токенов и **инвалидирует** старый refresh (ротация one‑time).
- `POST /auth/logout` — тело: `{ "refresh_token": "..." }`  
  Инвалидирует переданный refresh (кладёт его `jti` в Redis‑blacklist).

### Профиль

- `GET /me` — требует заголовок `Authorization: Bearer <access>`.

### Восстановление пароля

- `POST /auth/reset/request` — тело: `{ "email": "..." }`  
  Всегда отвечает 200, письмо приходит, если пользователь есть и активен.
- `POST /auth/reset/confirm` — тело: `{ "token": "...", "new_password": "..." }`  
  Меняет пароль и инвалидирует одноразовый токен сброса (через Redis‑blacklist).

Пример:

```bash
# login
curl -s -X POST http://localhost:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"test@example.com","password":"Passw0rd123"}' | jq

# /me
ACCESS=PASTE_ACCESS_HERE
curl -H "Authorization: Bearer $ACCESS" http://localhost:8000/me | jq
```

---

## Rate limiting

- `/auth/register` — 5 запросов в минуту на IP
- `/auth/login` — 10 запросов в минуту на IP
- `/auth/refresh` — 10 запросов в минуту на IP
- `/auth/reset/request` — 5 запросов в минуту на IP

Реализовано через `fastapi-limiter` + Redis, инициализация в `app.main` (lifespan).

---

## Миграции

- Автопрогон при старте контейнера: скрипт `entrypoint.sh` делает ретраи `alembic upgrade head` и затем запускает
  Uvicorn.
- Ручной прогон локально:
  ```bash
  poetry run alembic revision --autogenerate -m "message"
  poetry run alembic upgrade head
  ```

---

## Тесты

Требуется поднятый Postgres (5432 → localhost) и Redis (6379 → localhost). Проще всего — оставить Docker Compose
запущенным и прогнать тесты локально:

```bash
poetry run pytest -q
```

Покрывается сквозной сценарий: register → verify → login → `/me` → refresh (one‑time) → logout → reset password → login
новым паролем.

---

## Структура проекта (избранное)

```
app/
  api/
    routes/
      auth.py          # эндпоинты аутентификации
      user.py          # эндпоинт /me
  core/
    config.py          # настройки (Pydantic Settings)
    security.py        # bcrypt + JWT + Redis-blacklist helper’ы
    deps.py            # зависимость get_current_user
    redis_client.py    # общий Redis-клиент
  db/
    base.py            # Declarative Base + naming_convention
    models/
      user.py          # модель User
    session.py         # AsyncSession dependency
  schemas/
    auth.py            # pydantic-схемы для auth
    user.py            # pydantic-схема UserOut
  services/
    mailer.py          # aiosmtplib + Jinja2
  tests/
    conftest.py
    test_auth.py
  main.py
alembic/
  env.py               # target_metadata + URL из settings
  versions/            # миграции
entrypoint.sh          # автопрогон миграций и старт uvicorn
alembic.ini
docker-compose.yml
Dockerfile
pyproject.toml
README.md
```

---

## Проверка

- Приложение стартует (`/check` → ok), Swagger доступен.
- Регистрация проходит, письмо видно в MailHog, верификация успешна.
- Логин выдаёт пару токенов, `/me` отвечает с access.
- Refresh возвращает новую пару и инвалидирует старый refresh (повторный запрос со старым → 401).
- Logout инвалидирует refresh (повторный refresh → 401).
- Сброс пароля меняет пароль, токен одноразовый.
- Тесты `pytest` проходят локально.

---

import os

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://authuser:authpass@localhost:5432/authdb")
os.environ.setdefault("REDIS_HOST", "localhost")
os.environ.setdefault("SMTP_HOST", "localhost")

# ... верх файла (os.environ, импорты) без изменений ...

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from fastapi_limiter import FastAPILimiter

from app.main import app
from app.db.base import Base
from app.db.session import get_session
from app.core.redis_client import get_redis, close_redis
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession


# было scope="session" -> УБИРАЕМ (станет function-scope по умолчанию)
@pytest_asyncio.fixture
async def test_engine():
    engine = create_async_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
    async with engine.begin() as conn:
        # на всякий случай чистим и создаём заново схему
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def db_session(test_engine) -> AsyncSession:
    SessionLocal = async_sessionmaker(bind=test_engine, expire_on_commit=False, class_=AsyncSession)
    async with SessionLocal() as session:
        yield session


@pytest_asyncio.fixture(autouse=True)
async def override_get_session(db_session):
    async def _get_session_override():
        yield db_session
    app.dependency_overrides[get_session] = _get_session_override
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_session, None)


@pytest_asyncio.fixture(autouse=True)
async def flush_redis():
    r = get_redis()
    await r.flushdb()
    try:
        yield
    finally:
        await r.flushdb()


@pytest_asyncio.fixture
async def client():
    # Инициализируем лимитер вручную (без lifespan поддержки в httpx версии)
    redis = get_redis()
    try:
        await FastAPILimiter.init(redis)
    except Exception:
        pass

    transport = ASGITransport(app=app)  # без lifespan=
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    await close_redis()


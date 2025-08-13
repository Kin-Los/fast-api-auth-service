from __future__ import annotations

from contextlib import asynccontextmanager
from fastapi import FastAPI

from fastapi_limiter import FastAPILimiter

from app.core.config import settings
from app.api.routes.check import router as check_router
from app.api.routes.auth import router as auth_router
from app.api.routes.user import router as user_router
from app.core.redis_client import get_redis, close_redis


@asynccontextmanager
async def lifespan(app: FastAPI):
    # init rate limiter
    redis = get_redis()
    await FastAPILimiter.init(redis)
    yield
    await close_redis()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )
    app.include_router(check_router)
    app.include_router(auth_router)
    app.include_router(user_router)
    return app


app = create_app()

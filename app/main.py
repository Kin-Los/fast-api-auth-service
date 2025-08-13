from fastapi import FastAPI
from app.core.config import settings
from app.api.routes.check import router as check_router


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.APP_NAME,
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )
    app.include_router(check_router)
    return app


app = create_app()

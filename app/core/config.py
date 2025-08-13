from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "fastapi-auth"
    API_BASE_URL: str = "http://localhost:8000"
    DEBUG: bool = True

    # Security
    JWT_SECRET: str = "change_me_in_real_project"
    JWT_ALG: str = "HS256"
    ACCESS_TTL_MIN: int = 15
    REFRESH_TTL_DAYS: int = 30
    EMAIL_TOKEN_TTL_MIN: int = 30

    # DB
    DATABASE_URL: str = "postgresql+asyncpg://authuser:authpass@postgres:5432/authdb"

    # Redis
    REDIS_HOST: str = "redis"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0

    # Mail
    MAIL_FROM: str = "noreply@example.local"
    SMTP_HOST: str = "mailhog"
    SMTP_PORT: int = 1025

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")


settings = Settings()

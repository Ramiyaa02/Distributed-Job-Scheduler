from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+psycopg://postgres:postgres@localhost:5432/job_scheduler"
    APP_ENV: str = "development"
    AUTH_MODE: str = "dev"
    FIREBASE_PROJECT_ID: str | None = None
    FIREBASE_API_KEY: str | None = None
    ALLOWED_HOSTS: str = "*"

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()

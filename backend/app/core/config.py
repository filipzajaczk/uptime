from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

# Plik .env leży w katalogu głównym repozytorium (backend/app/core -> ../../..)
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    PROJECT_NAME: str = "Uptime Backend"
    API_V1_STR: str = "/api/v1"

    POSTGRES_SERVER: str = "db"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str  # sekret: tylko z .env lub zmiennej środowiskowej
    POSTGRES_DB: str = "uptime"

    WORKER_TOKEN: str  # sekret workerów: tylko z .env lub zmiennej środowiskowej

    # Katalog zapisu plików zrzutów ekranu WebP na VM1
    SCREENSHOTS_DIR: str = "/srv/data/uptime/screenshots"

    # Opcjonalne nadpisanie bazy (np. sqlite:// w testach); domyślnie PostgreSQL z POSTGRES_*.
    DATABASE_URL: str | None = None

    @property
    def SQLALCHEMY_DATABASE_URI(self) -> str | URL:
        if self.DATABASE_URL:
            return self.DATABASE_URL
        # URL.create poprawnie koduje znaki specjalne w haśle.
        return URL.create(
            "postgresql+psycopg2",
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_SERVER,
            port=self.POSTGRES_PORT,
            database=self.POSTGRES_DB,
        )

    model_config = SettingsConfigDict(
        case_sensitive=True,
        env_file=ENV_FILE,
        extra="ignore",
    )


settings = Settings()

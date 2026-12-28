"""Wspólna konfiguracja testów backendu: osobna baza SQLite zamiast PostgreSQL."""

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

# Ustawiamy przed importem aplikacji, bo silnik bazy powstaje przy imporcie app.core.database.
_db_file = Path(tempfile.mkdtemp()) / "test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_db_file.as_posix()}"
os.environ.setdefault("POSTGRES_PASSWORD", "test")
os.environ.setdefault("WORKER_TOKEN", "test-worker-token")


@pytest.fixture(scope="session", autouse=True)
def tables() -> Iterator[None]:
    import app.models  # noqa: F401
    from app.core.database import Base, engine

    Base.metadata.create_all(bind=engine)
    yield

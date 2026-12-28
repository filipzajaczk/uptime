"""Migracja b7e4f2a9c1d3: tabela optimizer_runs."""

from pathlib import Path

import app.models  # noqa: F401
import pytest
from alembic import command
from alembic.config import Config
from app.core.config import settings
from sqlalchemy import create_engine, inspect

BACKEND = Path(__file__).resolve().parents[2] / "backend"


@pytest.fixture
def url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    db_url = f"sqlite:///{(tmp_path / 'migracje.db').as_posix()}"
    monkeypatch.setattr(settings, "DATABASE_URL", db_url)
    return db_url


def test_optimizer_runs_downgrade_to_previous_revision(url: str) -> None:
    config = Config(BACKEND / "alembic.ini")
    command.upgrade(config, "head")
    assert "optimizer_runs" in inspect(create_engine(url)).get_table_names()

    # Jawna rewizja, żeby test nie zależał od liczby późniejszych migracji.
    command.downgrade(config, "a1b2c3d4e5f6")
    tables = inspect(create_engine(url)).get_table_names()
    assert "optimizer_runs" not in tables
    assert "settings" in tables

    command.upgrade(config, "head")
    command.check(config)

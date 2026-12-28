"""Migracje Alembic: schemat zgodny z modelami, także dla bazy sprzed Alembica."""

import json
from pathlib import Path

import app.models  # noqa: F401
import pytest
from alembic import command
from alembic.config import Config
from app.core.config import settings
from sqlalchemy import create_engine, inspect, text

BACKEND = Path(__file__).resolve().parents[2] / "backend"


@pytest.fixture
def url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    db_url = f"sqlite:///{(tmp_path / 'migracje.db').as_posix()}"
    monkeypatch.setattr(settings, "DATABASE_URL", db_url)
    return db_url


@pytest.fixture
def config() -> Config:
    return Config(BACKEND / "alembic.ini")


def create_legacy_targets(url: str) -> None:
    """Tabela targets ze starszej wersji (powstała z create_all)."""
    with create_engine(url).begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE targets (
                    id CHAR(36) NOT NULL PRIMARY KEY,
                    name VARCHAR(255) NOT NULL,
                    url VARCHAR(2048) NOT NULL,
                    protocol VARCHAR(16) NOT NULL,
                    check_interval_seconds INTEGER NOT NULL,
                    weight INTEGER NOT NULL,
                    is_active BOOLEAN NOT NULL,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL
                )
                """
            )
        )
        connection.execute(text("CREATE INDEX ix_targets_id ON targets (id)"))
        connection.execute(
            text(
                "INSERT INTO targets VALUES ('6efadee8-800f-416f-baa8-f39f63c527e9', 'Stary', "
                "'https://example.com', 'https', 60, 5, 1, '2026-11-05 12:00:00', "
                "'2026-11-05 12:00:00')"
            )
        )


def test_migration_matches_models(url: str, config: Config) -> None:
    command.upgrade(config, "head")
    command.check(config)


def test_migration_upgrades_existing_targets_table(url: str, config: Config) -> None:
    create_legacy_targets(url)
    command.upgrade(config, "head")
    command.check(config)
    with create_engine(url).connect() as connection:
        row = connection.execute(text("SELECT * FROM targets")).mappings().one()
    assert row["min_interval_seconds"] == 15
    assert row["max_interval_seconds"] == 600
    assert row["next_check_at"] == row["created_at"]

    # Weryfikacja uzupełnienia pola checks dla istniejącego celu https://example.com
    checks = row["checks"]
    if isinstance(checks, str):
        checks = json.loads(checks)
    assert set(checks) == {"ssl", "headers", "content", "dns", "whois", "screenshot"}


def test_downgrade_one_step(url: str, config: Config) -> None:
    """Weryfikacja kryterium akceptacji: downgrade o jeden krok (do 5c1e7a9d2b44)."""
    command.upgrade(config, "head")
    # Jawna rewizja zamiast "-1": po a1b2c3d4e5f6 są kolejne migracje (np. optimizer_runs).
    command.downgrade(config, "5c1e7a9d2b44")
    tables = inspect(create_engine(url)).get_table_names()
    assert "snapshots" not in tables
    assert "check_schedules" not in tables
    assert "settings" not in tables
    columns = [c["name"] for c in inspect(create_engine(url)).get_columns("targets")]
    assert "checks" not in columns

    # Ponowny upgrade do head musi przejść bez problemów
    command.upgrade(config, "head")
    tables_after = inspect(create_engine(url)).get_table_names()
    assert "snapshots" in tables_after
    assert "check_schedules" in tables_after
    assert "settings" in tables_after


def test_downgrade_removes_tables(url: str, config: Config) -> None:
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    assert inspect(create_engine(url)).get_table_names() == ["alembic_version"]


def test_old_whois_history_becomes_snapshots_with_contract_data(url: str, config: Config) -> None:
    """Migracja a1b2c3d4e5f6 przenosi whois_snapshots do snapshots z polami data z docs/api.md."""
    command.upgrade(config, "5c1e7a9d2b44")
    with create_engine(url).begin() as connection:
        connection.execute(
            text(
                "INSERT INTO targets (id, name, url, protocol, check_interval_seconds, weight, "
                "is_active, created_at, updated_at, min_interval_seconds, max_interval_seconds, "
                "status) VALUES ('6efadee8-800f-416f-baa8-f39f63c527e9', 'Cel', "
                "'https://www.example.com/strona', 'https', 60, 5, 1, '2026-11-05 12:00:00', "
                "'2026-11-05 12:00:00', 15, 600, 'up')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO whois_snapshots (id, target_id, registrar, creation_date, "
                "expiration_date, name_servers, content_hash, changes, captured_at) VALUES "
                "('c9a1c2d4-1111-4222-8333-444455556666', '6efadee8-800f-416f-baa8-f39f63c527e9', "
                "'NASK', '1995-08-14 04:00:00', '2027-08-13 04:00:00', '[\"a.dns.pl\"]', "
                f"'{'a' * 64}', '[\"NS: b → a\"]', '2026-11-05 12:00:00')"
            )
        )
    command.upgrade(config, "head")
    with create_engine(url).connect() as connection:
        row = connection.execute(
            text("SELECT kind, hash, data, changed, changes FROM snapshots")
        ).one()
    assert row.kind == "whois"
    assert row.hash == "a" * 64
    assert json.loads(row.data) == {
        "domain": "www.example.com",
        "registrar": "NASK",
        "creation_date": "1995-08-14T04:00:00Z",
        "expiration_date": "2027-08-13T04:00:00Z",
        "name_servers": ["a.dns.pl"],
    }
    assert row.changed == 1
    assert json.loads(row.changes) == ["NS: b → a"]


def test_whois_snapshots_dropped_and_restored_on_downgrade(url: str, config: Config) -> None:
    """Stara tabela WHOIS znika po migracji, downgrade odtwarza ją pustą."""
    command.upgrade(config, "head")
    assert "whois_snapshots" not in inspect(create_engine(url)).get_table_names()
    command.downgrade(config, "b7e4f2a9c1d3")
    assert "whois_snapshots" in inspect(create_engine(url)).get_table_names()
    command.upgrade(config, "head")
    assert "whois_snapshots" not in inspect(create_engine(url)).get_table_names()


def test_protocol_follows_url_scheme(url: str, config: Config) -> None:
    """Cel https z adresem http:// dostaje protokół http i traci kontrolę ssl z terminem."""
    command.upgrade(config, "c5d2e8f1a4b6")
    target = "6efadee8-800f-416f-baa8-f39f63c527e9"
    with create_engine(url).begin() as connection:
        connection.execute(
            text(
                "INSERT INTO targets (id, name, url, protocol, check_interval_seconds, weight, "
                "is_active, created_at, updated_at, min_interval_seconds, max_interval_seconds, "
                "status, checks) VALUES (:id, 'Pokaz', 'http://192.168.1.32/t/demo-pokaz', "
                "'https', 15, 8, 1, '2026-11-10 12:00:00', '2026-11-10 12:00:00', 15, 600, 'up', "
                "'[\"ssl\", \"headers\", \"content\", \"screenshot\"]')"
            ),
            {"id": target},
        )
        for kind in ("ssl", "headers"):
            connection.execute(
                text(
                    "INSERT INTO check_schedules (target_id, kind, next_at) "
                    "VALUES (:id, :kind, '2026-11-10 12:00:00')"
                ),
                {"id": target, "kind": kind},
            )
    command.upgrade(config, "head")
    with create_engine(url).connect() as connection:
        row = connection.execute(text("SELECT protocol, checks FROM targets")).one()
        kinds = connection.execute(text("SELECT kind FROM check_schedules")).scalars().all()
    assert row.protocol == "http"
    assert json.loads(row.checks) == ["headers", "content", "screenshot"]
    assert kinds == ["headers"]


def test_no_duplicate_indexes(url: str, config: Config) -> None:
    command.upgrade(config, "head")
    inspector = inspect(create_engine(url))
    assert [i["name"] for i in inspector.get_indexes("snapshots")] == []
    assert [i["name"] for i in inspector.get_indexes("check_schedules")] == [
        "ix_check_schedules_kind_next_at"
    ]

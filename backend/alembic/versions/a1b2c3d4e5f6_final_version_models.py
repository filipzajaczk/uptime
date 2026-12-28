"""final version models: snapshots, check schedules, settings, target checks

Revision ID: a1b2c3d4e5f6
Revises: 5c1e7a9d2b44
Create Date: 2026-11-10 20:00:00.000000

"""

import ipaddress
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from urllib.parse import urlsplit

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "5c1e7a9d2b44"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUID = sa.CHAR(36)


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def _extract_host(url: str, protocol: str) -> str:
    if protocol in ("http", "https"):
        parts = urlsplit(url)
        return parts.hostname or ""
    cleaned = url.split("/")[0].strip()
    if ":" in cleaned and not cleaned.startswith("["):
        return cleaned.split(":")[0]
    return cleaned


def _get_default_checks(protocol: str, url: str) -> list[str]:
    if protocol not in ("http", "https"):
        return []
    host = _extract_host(url, protocol)
    has_domain = bool(host) and not _is_ip(host)

    checks = []
    if protocol == "https":
        checks.append("ssl")
    checks.extend(["headers", "content"])
    if has_domain:
        checks.extend(["dns", "whois"])
    checks.append("screenshot")
    return checks


def _iso_z(value: datetime | None) -> str | None:
    """Czas w formacie odpowiedzi API: UTC z Z (docs/api.md, „Zasady wspólne”)."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def upgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    # 1. Dodanie kolumny checks do targets
    if is_sqlite:
        with op.batch_alter_table("targets") as batch_op:
            batch_op.add_column(sa.Column("checks", sa.JSON(), nullable=True))
    else:
        op.add_column(
            "targets",
            sa.Column(
                "checks",
                sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
                nullable=True,
            ),
        )

    # 2. Uzupełnienie istniejących celów wartościami domyślnymi
    targets_table = sa.table(
        "targets",
        sa.column("id", GUID),
        sa.column("url", sa.String),
        sa.column("protocol", sa.String),
        sa.column("checks", sa.JSON),
    )

    results = bind.execute(
        sa.select(targets_table.c.id, targets_table.c.url, targets_table.c.protocol)
    ).fetchall()

    for row in results:
        default_checks = _get_default_checks(row.protocol, row.url)
        bind.execute(
            targets_table.update().where(targets_table.c.id == row.id).values(checks=default_checks)
        )

    # Ustawienie NOT NULL
    if is_sqlite:
        with op.batch_alter_table("targets") as batch_op:
            batch_op.alter_column("checks", nullable=False)
    else:
        op.alter_column("targets", "checks", nullable=False)

    # 3. Tabela snapshots
    op.create_table(
        "snapshots",
        sa.Column("id", GUID, primary_key=True),
        sa.Column(
            "target_id",
            GUID,
            sa.ForeignKey("targets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("error_type", sa.String(64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("hash", sa.String(64), nullable=True),
        sa.Column(
            "data",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=True,
        ),
        sa.Column("changed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "changes",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
            server_default="[]",
        ),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("diff_path", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "target_id",
            "kind",
            "captured_at",
            name="uq_snapshots_target_kind_captured_at",
        ),
    )
    # Bez osobnych indeksów: ograniczenie unikalności (target_id, kind, captured_at) ma własny
    # indeks, który obsługuje też zapytania po samym target_id, a id jest kluczem głównym.

    # 4. Tabela check_schedules
    op.create_table(
        "check_schedules",
        sa.Column(
            "target_id",
            GUID,
            sa.ForeignKey("targets.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("kind", sa.String(32), primary_key=True, nullable=False),
        sa.Column("next_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_until", sa.DateTime(timezone=True), nullable=True),
    )
    # GET /worker/checks filtruje po kind i next_at, więc wystarcza jeden indeks złożony.
    op.create_index(
        "ix_check_schedules_kind_next_at",
        "check_schedules",
        ["kind", "next_at"],
    )

    # Uzupełnienie check_schedules dla istniejących celów
    now = datetime.now(UTC)
    check_schedules_table = sa.table(
        "check_schedules",
        sa.column("target_id", GUID),
        sa.column("kind", sa.String),
        sa.column("next_at", sa.DateTime(timezone=True)),
        sa.column("claimed_until", sa.DateTime(timezone=True)),
    )
    for row in results:
        default_checks = _get_default_checks(row.protocol, row.url)
        for kind in default_checks:
            bind.execute(
                check_schedules_table.insert().values(
                    target_id=row.id,
                    kind=kind,
                    next_at=now,
                    claimed_until=None,
                )
            )

    # 5. Tabela settings + domyślny rekord
    op.create_table(
        "settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "check_budget_per_minute",
            sa.Integer(),
            nullable=False,
            server_default="60",
        ),
        sa.Column("optimizer_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "check_intervals",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "screenshot_diff_threshold",
            sa.Float(),
            nullable=False,
            server_default="5.0",
        ),
        sa.Column("cert_warning_days", sa.Integer(), nullable=False, server_default="14"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    settings_table = sa.table(
        "settings",
        sa.column("id", sa.Integer),
        sa.column("check_budget_per_minute", sa.Integer),
        sa.column("optimizer_enabled", sa.Boolean),
        sa.column("check_intervals", sa.JSON),
        sa.column("screenshot_diff_threshold", sa.Float),
        sa.column("cert_warning_days", sa.Integer),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    default_intervals = {
        "ssl": 21600,
        "headers": 3600,
        "content": 1800,
        "dns": 3600,
        "whois": 43200,
        "screenshot": 3600,
    }
    bind.execute(
        settings_table.insert().values(
            id=1,
            check_budget_per_minute=60,
            optimizer_enabled=False,
            check_intervals=default_intervals,
            screenshot_diff_threshold=5.0,
            cert_warning_days=14,
            updated_at=now,
        )
    )

    # 6. Kopia rekordów z whois_snapshots do snapshots (kind='whois'), z polami `data` jak
    # w docs/api.md (domain, registrar, creation_date, expiration_date, name_servers).
    # Tabela whois_snapshots zostaje: nie używa jej żadne API, tylko app/services/whois.py
    # z testami. Usuwamy ją w osobnej migracji, gdy worker zacznie wysyłać migawki.
    inspector = sa.inspect(bind)
    if "whois_snapshots" in inspector.get_table_names():
        whois_table = sa.table(
            "whois_snapshots",
            sa.column("id", GUID),
            sa.column("target_id", GUID),
            sa.column("captured_at", sa.DateTime(timezone=True)),
            sa.column("content_hash", sa.String),
            sa.column("registrar", sa.String),
            sa.column("creation_date", sa.DateTime(timezone=True)),
            sa.column("expiration_date", sa.DateTime(timezone=True)),
            sa.column("name_servers", sa.JSON),
            sa.column("changes", sa.JSON),
        )
        snapshots_table = sa.table(
            "snapshots",
            sa.column("id", GUID),
            sa.column("target_id", GUID),
            sa.column("kind", sa.String),
            sa.column("captured_at", sa.DateTime(timezone=True)),
            sa.column("ok", sa.Boolean),
            sa.column("error_type", sa.String),
            sa.column("error_message", sa.Text),
            sa.column("hash", sa.String),
            sa.column("data", sa.JSON),
            sa.column("changed", sa.Boolean),
            sa.column("changes", sa.JSON),
            sa.column("file_path", sa.Text),
            sa.column("diff_path", sa.Text),
        )
        hosts = {str(row.id): _extract_host(row.url, row.protocol) for row in results}
        whois_rows = bind.execute(sa.select(whois_table)).fetchall()
        for w in whois_rows:
            raw_changes = w.changes
            if isinstance(raw_changes, str):
                try:
                    changes_list = json.loads(raw_changes)
                except Exception:
                    changes_list = [raw_changes]
            elif isinstance(raw_changes, list):
                changes_list = raw_changes
            else:
                changes_list = []

            raw_ns = w.name_servers
            if isinstance(raw_ns, str):
                try:
                    ns_list = json.loads(raw_ns)
                except Exception:
                    ns_list = [raw_ns]
            elif isinstance(raw_ns, list):
                ns_list = raw_ns
            else:
                ns_list = []

            data_obj = {
                "domain": hosts.get(str(w.target_id)),
                "registrar": w.registrar,
                "creation_date": _iso_z(w.creation_date),
                "expiration_date": _iso_z(w.expiration_date),
                "name_servers": ns_list,
            }
            bind.execute(
                snapshots_table.insert().values(
                    id=str(w.id),
                    target_id=str(w.target_id),
                    kind="whois",
                    captured_at=w.captured_at,
                    ok=True,
                    error_type=None,
                    error_message=None,
                    hash=w.content_hash,
                    data=data_obj,
                    changed=bool(changes_list),
                    changes=changes_list,
                    file_path=None,
                    diff_path=None,
                )
            )


def downgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    op.drop_table("settings")

    op.drop_index("ix_check_schedules_kind_next_at", table_name="check_schedules")
    op.drop_table("check_schedules")

    op.drop_table("snapshots")

    if is_sqlite:
        with op.batch_alter_table("targets") as batch_op:
            batch_op.drop_column("checks")
    else:
        op.drop_column("targets", "checks")

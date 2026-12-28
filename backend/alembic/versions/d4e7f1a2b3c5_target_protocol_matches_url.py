"""target protocol matches url: protokół celu HTTP(S) zgodny ze schematem adresu

Revision ID: d4e7f1a2b3c5
Revises: c5d2e8f1a4b6
Create Date: 2026-11-15

Backend wcześniej przyjmował cel z protocol = https i adresem http:// (i odwrotnie). Teraz
walidacja to odrzuca, a ta migracja poprawia zapisane cele: protokół bierze ze schematu adresu,
bo to adres decyduje, z czym worker się łączy. Cel, który staje się http, traci kontrolę ssl
(nie ma certyfikatu) razem z jej terminem w check_schedules. Downgrade nic nie zmienia.
"""

import json
from collections.abc import Sequence
from urllib.parse import urlsplit

import sqlalchemy as sa
from alembic import op

revision: str = "d4e7f1a2b3c5"
down_revision: str | None = "c5d2e8f1a4b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    targets = sa.table(
        "targets",
        sa.column("id", sa.CHAR(36)),
        sa.column("url", sa.String),
        sa.column("protocol", sa.String),
        sa.column("checks", sa.JSON),
    )
    schedules = sa.table(
        "check_schedules", sa.column("target_id", sa.CHAR(36)), sa.column("kind", sa.String)
    )
    rows = bind.execute(
        sa.select(targets.c.id, targets.c.url, targets.c.protocol, targets.c.checks).where(
            targets.c.protocol.in_(("http", "https"))
        )
    ).fetchall()
    for row in rows:
        scheme = urlsplit(row.url).scheme.lower()
        if scheme not in ("http", "https") or scheme == row.protocol:
            continue
        checks = row.checks
        if isinstance(checks, str):  # SQLite zwraca JSON jako tekst
            checks = json.loads(checks)
        checks = list(checks or [])
        if scheme == "http" and "ssl" in checks:
            checks.remove("ssl")
            bind.execute(
                sa.delete(schedules).where(
                    schedules.c.target_id == row.id, schedules.c.kind == "ssl"
                )
            )
        bind.execute(
            sa.update(targets).where(targets.c.id == row.id).values(protocol=scheme, checks=checks)
        )


def downgrade() -> None:
    # Poprawka danych: poprzedniego, niespójnego protokołu nie odtwarzamy.
    pass

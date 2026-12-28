"""drop whois_snapshots: historia WHOIS jest w snapshots (kind = whois)

Revision ID: c5d2e8f1a4b6
Revises: b7e4f2a9c1d3
Create Date: 2026-11-13

Dane ze starej tabeli skopiowała do snapshots migracja a1b2c3d4e5f6, a worker
wysyła WHOIS jako migawki, więc tabela nie ma już czytelników ani piszących.
Downgrade odtwarza pustą tabelę (dane są w snapshots).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c5d2e8f1a4b6"
down_revision: str | None = "b7e4f2a9c1d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUID = sa.CHAR(36)


def upgrade() -> None:
    if "whois_snapshots" not in sa.inspect(op.get_bind()).get_table_names():
        return
    with op.batch_alter_table("whois_snapshots", schema=None) as batch_op:
        batch_op.drop_index("ix_whois_snapshots_target_captured_at")
    op.drop_table("whois_snapshots")


def downgrade() -> None:
    op.create_table(
        "whois_snapshots",
        sa.Column("id", GUID, nullable=False),
        sa.Column("target_id", GUID, nullable=False),
        sa.Column("registrar", sa.String(length=255), nullable=True),
        sa.Column("creation_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expiration_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("name_servers", sa.JSON(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("changes", sa.JSON(), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["target_id"], ["targets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("whois_snapshots", schema=None) as batch_op:
        batch_op.create_index(
            "ix_whois_snapshots_target_captured_at", ["target_id", "captured_at"], unique=False
        )

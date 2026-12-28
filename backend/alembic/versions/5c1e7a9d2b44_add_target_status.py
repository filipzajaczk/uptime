"""add target status and single open incident per target

Revision ID: 5c1e7a9d2b44
Revises: 30513e61a7b1
Create Date: 2026-11-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5c1e7a9d2b44"
down_revision: str | None = "30513e61a7b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "targets",
        sa.Column("status", sa.String(length=16), server_default="unknown", nullable=False),
    )
    op.add_column("targets", sa.Column("status_changed_at", sa.DateTime(timezone=True)))
    op.create_index(
        "uq_incidents_open_target",
        "incidents",
        ["target_id"],
        unique=True,
        postgresql_where=sa.text("resolved_at IS NULL"),
        sqlite_where=sa.text("resolved_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_incidents_open_target",
        table_name="incidents",
        postgresql_where=sa.text("resolved_at IS NULL"),
        sqlite_where=sa.text("resolved_at IS NULL"),
    )
    op.drop_column("targets", "status_changed_at")
    op.drop_column("targets", "status")

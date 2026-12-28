"""add claimed_until and last_checked_at to targets

Revision ID: 30513e61a7b1
Revises: 03eed64ef372
Create Date: 2026-11-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "30513e61a7b1"
down_revision: str | None = "03eed64ef372"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [c["name"] for c in inspector.get_columns("targets")]

    if "claimed_until" not in columns:
        op.add_column(
            "targets",
            sa.Column("claimed_until", sa.DateTime(timezone=True), nullable=True),
        )
    if "last_checked_at" not in columns:
        op.add_column(
            "targets",
            sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    columns = [c["name"] for c in inspector.get_columns("targets")]

    if "last_checked_at" in columns:
        op.drop_column("targets", "last_checked_at")
    if "claimed_until" in columns:
        op.drop_column("targets", "claimed_until")

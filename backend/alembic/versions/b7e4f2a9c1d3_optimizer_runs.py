"""optimizer runs: wyniki POST /optimizer/run dla GET /optimizer/last

Revision ID: b7e4f2a9c1d3
Revises: a1b2c3d4e5f6
Create Date: 2026-11-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b7e4f2a9c1d3"
down_revision: str | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "optimizer_runs",
        sa.Column("id", sa.CHAR(36), primary_key=True),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("method", sa.String(16), nullable=False),
        sa.Column("applied", sa.Boolean(), nullable=False),
        sa.Column("budget_per_minute", sa.Integer(), nullable=False),
        sa.Column("budget_used", sa.Float(), nullable=False),
        sa.Column("objective", sa.Float(), nullable=False),
        sa.Column(
            "assignments",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
    )
    op.create_index("ix_optimizer_runs_run_at", "optimizer_runs", ["run_at"])


def downgrade() -> None:
    op.drop_index("ix_optimizer_runs_run_at", table_name="optimizer_runs")
    op.drop_table("optimizer_runs")

"""create targets, check_results and incidents tables

Revision ID: 7992cd941840
Revises:
Create Date: 2026-11-05 19:32:05.822029

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7992cd941840"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUID = sa.CHAR(36)


def _new_target_columns() -> list[sa.Column]:
    """Kolumny, których nie ma w tabeli targets utworzonej przed Alembicem."""
    return [
        sa.Column("min_interval_seconds", sa.Integer(), server_default="15", nullable=False),
        sa.Column("max_interval_seconds", sa.Integer(), server_default="600", nullable=False),
        sa.Column("next_check_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    """Upgrade schema."""
    # Starsza baza może mieć już tabelę targets z Base.metadata.create_all.
    if sa.inspect(op.get_bind()).has_table("targets"):
        with op.batch_alter_table("targets", schema=None) as batch_op:
            for column in _new_target_columns():
                batch_op.add_column(column)
        op.execute("UPDATE targets SET next_check_at = created_at")
    else:
        op.create_table(
            "targets",
            sa.Column("id", GUID, nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("url", sa.String(length=2048), nullable=False),
            sa.Column("protocol", sa.String(length=16), nullable=False),
            sa.Column("check_interval_seconds", sa.Integer(), nullable=False),
            sa.Column("weight", sa.Integer(), nullable=False),
            *_new_target_columns(),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        with op.batch_alter_table("targets", schema=None) as batch_op:
            batch_op.create_index(batch_op.f("ix_targets_id"), ["id"], unique=False)

    op.create_table(
        "check_results",
        sa.Column("id", GUID, nullable=False),
        sa.Column("target_id", GUID, nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("response_time_ms", sa.Float(), nullable=True),
        sa.Column("error_type", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["target_id"], ["targets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("target_id", "checked_at", name="uq_check_results_target_checked_at"),
    )
    with op.batch_alter_table("check_results", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_check_results_checked_at"), ["checked_at"], unique=False
        )

    op.create_table(
        "incidents",
        sa.Column("id", GUID, nullable=False),
        sa.Column("target_id", GUID, nullable=False),
        sa.Column("error_type", sa.String(length=64), nullable=True),
        sa.Column("cause", sa.String(length=255), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("downtime_seconds", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["target_id"], ["targets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("incidents", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_incidents_target_id"), ["target_id"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("incidents", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_incidents_target_id"))

    op.drop_table("incidents")
    with op.batch_alter_table("check_results", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_check_results_checked_at"))

    op.drop_table("check_results")
    with op.batch_alter_table("targets", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_targets_id"))

    op.drop_table("targets")

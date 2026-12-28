"""create whois_snapshots table

Revision ID: 03eed64ef372
Revises: 7992cd941840
Create Date: 2026-11-05 21:54:19.288706

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "03eed64ef372"
down_revision: str | Sequence[str] | None = "7992cd941840"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUID = sa.CHAR(36)


def upgrade() -> None:
    """Upgrade schema."""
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


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("whois_snapshots", schema=None) as batch_op:
        batch_op.drop_index("ix_whois_snapshots_target_captured_at")

    op.drop_table("whois_snapshots")

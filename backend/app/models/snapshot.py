import uuid

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.types import JSON

from app.core.database import Base
from app.models.target import GUID


class Snapshot(Base):
    """Migawka kontroli okresowej (docs/api.md, „Kontrole okresowe i migawki”)."""

    __tablename__ = "snapshots"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    target_id = Column(
        GUID(),
        ForeignKey("targets.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind = Column(String(32), nullable=False)  # ssl, headers, content, dns, whois, screenshot
    captured_at = Column(DateTime(timezone=True), nullable=False)
    ok = Column(Boolean, nullable=False, default=True)
    error_type = Column(String(64), nullable=True)
    error_message = Column(Text, nullable=True)
    hash = Column(String(64), nullable=True)
    data = Column(JSON().with_variant(JSONB, "postgresql"), nullable=True)
    changed = Column(Boolean, nullable=False, default=False)
    changes = Column(JSON().with_variant(JSONB, "postgresql"), nullable=False, default=list)
    file_path = Column(Text, nullable=True)
    diff_path = Column(Text, nullable=True)

    target = relationship("Target", back_populates="snapshots")

    # Ponowna wysyłka migawki nie tworzy duplikatu. Indeks tego ograniczenia obsługuje też
    # historię celu i ostatnią migawkę danego rodzaju.
    __table_args__ = (
        UniqueConstraint(
            "target_id",
            "kind",
            "captured_at",
            name="uq_snapshots_target_kind_captured_at",
        ),
    )

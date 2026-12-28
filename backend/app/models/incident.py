import uuid
from datetime import UTC, datetime

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import relationship

from app.core.database import Base
from app.models.target import GUID


class Incident(Base):
    """Jedna awaria: `started_at` to jej początek, `resolved_at` powrót (pusty, gdy trwa)."""

    __tablename__ = "incidents"
    # Cel może mieć najwyżej jedną otwartą awarię.
    __table_args__ = (
        Index(
            "uq_incidents_open_target",
            "target_id",
            unique=True,
            postgresql_where=text("resolved_at IS NULL"),
            sqlite_where=text("resolved_at IS NULL"),
        ),
    )

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    target_id = Column(
        GUID(), ForeignKey("targets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    error_type = Column(String(64), nullable=True)
    cause = Column(String(255), nullable=True)
    started_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    downtime_seconds = Column(Integer, nullable=True)

    target = relationship("Target", back_populates="incidents")

from sqlalchemy import Column, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import relationship

from app.core.database import Base
from app.models.target import GUID


class CheckSchedule(Base):
    """Termin następnej kontroli okresowej danego rodzaju dla celu (GET /worker/checks)."""

    __tablename__ = "check_schedules"

    target_id = Column(
        GUID(),
        ForeignKey("targets.id", ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
    )
    kind = Column(String(32), primary_key=True, nullable=False)
    next_at = Column(DateTime(timezone=True), nullable=False)
    claimed_until = Column(DateTime(timezone=True), nullable=True)

    target = relationship("Target", back_populates="check_schedules")

    __table_args__ = (Index("ix_check_schedules_kind_next_at", "kind", "next_at"),)

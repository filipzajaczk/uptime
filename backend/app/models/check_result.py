import uuid

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.core.database import Base
from app.models.target import GUID


class CheckResult(Base):
    """Wynik sprawdzenia. Nazwy pól jak w checker.availability.CheckResult i docs/api.md."""

    __tablename__ = "check_results"
    # Ponowna wysyłka wyniku nie tworzy duplikatu. Ten sam indeks obsługuje historię celu.
    __table_args__ = (
        UniqueConstraint("target_id", "checked_at", name="uq_check_results_target_checked_at"),
    )

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    target_id = Column(GUID(), ForeignKey("targets.id", ondelete="CASCADE"), nullable=False)
    checked_at = Column(DateTime(timezone=True), nullable=False, index=True)
    ok = Column(Boolean, nullable=False)
    status_code = Column(Integer, nullable=True)  # brak dla TCP i gdy nie było odpowiedzi HTTP
    response_time_ms = Column(Float, nullable=True)
    error_type = Column(String(64), nullable=True)
    error_message = Column(Text, nullable=True)

    target = relationship("Target", back_populates="check_results")

import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import JSON

from app.core.database import Base
from app.models.target import GUID


class OptimizerRun(Base):
    """Wynik jednego uruchomienia optymalizatora (POST /optimizer/run), źródło GET /optimizer/last."""

    __tablename__ = "optimizer_runs"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    run_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        index=True,
    )
    method = Column(String(16), nullable=False)  # solver, heuristic
    applied = Column(Boolean, nullable=False)
    budget_per_minute = Column(Integer, nullable=False)
    budget_used = Column(Float, nullable=False)
    objective = Column(Float, nullable=False)
    # Lista przypisań w formacie odpowiedzi API. Kopia, a nie klucz obcy: wynik zostaje
    # czytelny także po usunięciu celu.
    assignments = Column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=list,
    )

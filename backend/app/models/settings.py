from datetime import UTC, datetime

from sqlalchemy import Boolean, Column, DateTime, Float, Integer
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import JSON

from app.core.database import Base

DEFAULT_CHECK_INTERVALS = {
    "ssl": 21600,
    "headers": 3600,
    "content": 1800,
    "dns": 3600,
    "whois": 43200,
    "screenshot": 3600,
}


class Settings(Base):
    __tablename__ = "settings"

    id = Column(Integer, primary_key=True, default=1)
    check_budget_per_minute = Column(Integer, nullable=False, default=60)
    optimizer_enabled = Column(Boolean, nullable=False, default=False)
    check_intervals = Column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=lambda: dict(DEFAULT_CHECK_INTERVALS),
    )
    screenshot_diff_threshold = Column(Float, nullable=False, default=5.0)
    cert_warning_days = Column(Integer, nullable=False, default=14)
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

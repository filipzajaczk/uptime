import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, Column, DateTime, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.types import CHAR, JSON, TypeDecorator

from app.core.database import Base


class GUID(TypeDecorator):
    impl = CHAR(36)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return str(value)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return uuid.UUID(str(value))


class Target(Base):
    __tablename__ = "targets"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4, index=True)
    name = Column(String(255), nullable=False)
    url = Column(String(2048), nullable=False)
    protocol = Column(String(16), nullable=False, default="https")
    check_interval_seconds = Column(Integer, nullable=False, default=60)
    weight = Column(Integer, nullable=False, default=5)  # waga ważności dla optymalizatora (F1, F8)
    min_interval_seconds = Column(Integer, nullable=False, server_default="15")
    max_interval_seconds = Column(Integer, nullable=False, server_default="600")
    next_check_at = Column(DateTime(timezone=True), nullable=True)
    claimed_until = Column(DateTime(timezone=True), nullable=True)
    last_checked_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(16), nullable=False, server_default="unknown")  # unknown, up, down
    status_changed_at = Column(DateTime(timezone=True), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    checks = Column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=False,
        default=list,
    )
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    # Wiersze podrzędne usuwa baza (ON DELETE CASCADE), bez ładowania historii do pamięci.
    check_results = relationship(
        "CheckResult", back_populates="target", cascade="all, delete-orphan", passive_deletes=True
    )
    incidents = relationship(
        "Incident", back_populates="target", cascade="all, delete-orphan", passive_deletes=True
    )
    snapshots = relationship(
        "Snapshot", back_populates="target", cascade="all, delete-orphan", passive_deletes=True
    )
    check_schedules = relationship(
        "CheckSchedule", back_populates="target", cascade="all, delete-orphan", passive_deletes=True
    )

"""Stan celu i incydenty (F6): awaria otwiera Incident, powrót go zamyka."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.incident import Incident
from app.models.target import Target

STATUS_UNKNOWN = "unknown"
STATUS_UP = "up"
STATUS_DOWN = "down"

CAUSE_MAX_LENGTH = 255

AlertType = Literal["down", "up"]


@dataclass(frozen=True)
class Transition:
    status: str
    alert: AlertType | None = None


@dataclass(frozen=True)
class Alert:
    type: AlertType
    downtime_seconds: int | None = None


def as_utc(value: datetime | None) -> datetime | None:
    """SQLite w testach zwraca daty bez strefy, PostgreSQL ze strefą."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def next_state(status: str, ok: bool, confirmed: bool) -> Transition:
    """Przejście stanu po wyniku. Niepotwierdzona porażka to chwilowy błąd, stan zostaje."""
    if ok:
        return Transition(STATUS_UP, "up" if status == STATUS_DOWN else None)
    if confirmed:
        return Transition(STATUS_DOWN, None if status == STATUS_DOWN else "down")
    return Transition(status)


def _downtime_seconds(incident: Incident) -> int | None:
    resolved_at = as_utc(incident.resolved_at)
    if resolved_at is None:
        return None
    return max(0, int((resolved_at - as_utc(incident.started_at)).total_seconds()))


def apply_result(
    db: Session,
    target: Target,
    *,
    ok: bool,
    confirmed: bool,
    checked_at: datetime,
    error_type: str | None,
    error_message: str | None,
) -> Alert | None:
    """Zmienia stan celu i incydent. Zapis wykonuje wywołujący razem z wynikiem sprawdzenia."""
    transition = next_state(target.status, ok, confirmed)
    if transition.status != target.status:
        target.status = transition.status
        target.status_changed_at = checked_at

    if transition.alert == "down":
        db.add(
            Incident(
                target_id=target.id,
                error_type=error_type,
                cause=error_message[:CAUSE_MAX_LENGTH] if error_message else None,
                started_at=checked_at,
            )
        )
        return Alert("down")

    if transition.alert == "up":
        incident = (
            db.query(Incident)
            .filter(Incident.target_id == target.id, Incident.resolved_at.is_(None))
            .first()
        )
        if incident is None:
            return Alert("up")
        incident.resolved_at = checked_at
        incident.downtime_seconds = _downtime_seconds(incident)
        return Alert("up", incident.downtime_seconds)

    return None


def alert_for_result(db: Session, target_id: UUID, checked_at: datetime) -> Alert | None:
    """Alert zapisanego wyniku. Odpowiedź na ponowioną wysyłkę musi być taka sama jak pierwsza."""
    incidents = db.query(Incident).filter(Incident.target_id == target_id)
    if incidents.filter(Incident.started_at == checked_at).first():
        return Alert("down")
    resolved = incidents.filter(Incident.resolved_at == checked_at).first()
    if resolved:
        return Alert("up", resolved.downtime_seconds)
    return None

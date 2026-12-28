from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.settings import SettingsResponse, SettingsUpdate
from app.services.optimizer import run_if_enabled
from app.services.settings import get_settings

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=SettingsResponse)
def read_settings(db: Session = Depends(get_db)):
    settings = get_settings(db)
    db.commit()
    return settings


@router.patch("", response_model=SettingsResponse)
def update_settings(settings_in: SettingsUpdate, db: Session = Depends(get_db)):
    settings = get_settings(db)
    changes = settings_in.model_dump(exclude_unset=True)
    # Budżet albo włączenie automatu zmienia wynik optymalizatora, więc wtedy go uruchamiamy.
    rerun = (
        changes.get("check_budget_per_minute", settings.check_budget_per_minute)
        != settings.check_budget_per_minute
        or (changes.get("optimizer_enabled") is True and not settings.optimizer_enabled)
    )

    if "check_intervals" in changes:
        # Nowy słownik zamiast zmiany w miejscu, bo SQLAlchemy nie śledzi mutacji kolumny JSON.
        changes["check_intervals"] = {**settings.check_intervals, **changes["check_intervals"]}
    for field, value in changes.items():
        setattr(settings, field, value)
    # Jawnie, bo onupdate nie zadziała, gdy PATCH nie zmienia żadnej wartości.
    settings.updated_at = datetime.now(UTC)

    db.commit()
    if rerun:
        run_if_enabled(db, "zmiana ustawień")
    db.refresh(settings)
    return settings

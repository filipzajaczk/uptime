from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.exceptions import RequestValidationError
from pydantic import AwareDatetime, ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.check_result import CheckResult
from app.models.check_schedule import CheckSchedule
from app.models.snapshot import Snapshot
from app.models.target import Target
from app.schemas.check_result import CheckResultResponse
from app.schemas.snapshot import SnapshotKindAny, SnapshotResponse
from app.schemas.target import TargetCreate, TargetResponse, TargetUpdate
from app.schemas.uptime import TargetUptimeResponse
from app.services.optimizer import MODEL_FIELDS, run_if_enabled

router = APIRouter(prefix="/targets", tags=["targets"])


def _get_target_or_404(id: UUID, db: Session) -> Target:
    target = db.get(Target, id)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cel nie istnieje")
    return target


def _sync_check_schedules(
    target_id: UUID,
    current_checks: list[str],
    new_checks: list[str],
    now: datetime,
    db: Session,
) -> None:
    current_set = set(current_checks or [])
    new_set = set(new_checks or [])

    to_remove = current_set - new_set
    if to_remove:
        db.query(CheckSchedule).filter(
            CheckSchedule.target_id == target_id,
            CheckSchedule.kind.in_(to_remove),
        ).delete(synchronize_session=False)

    to_add = new_set - current_set
    for kind in to_add:
        db.add(
            CheckSchedule(
                target_id=target_id,
                kind=kind,
                next_at=now,
                claimed_until=None,
            )
        )


@router.post("/", response_model=TargetResponse, status_code=status.HTTP_201_CREATED)
def create_target(target_in: TargetCreate, db: Session = Depends(get_db)):
    now = datetime.now(UTC)
    # next_check_at = created_at, więc nowy cel jest sprawdzany od razu (docs/api.md).
    # Tak samo kontrole okresowe: każda włączona ma termin „teraz”.
    target = Target(
        **target_in.model_dump(),
        created_at=now,
        updated_at=now,
        next_check_at=now,
    )
    db.add(target)
    db.flush()

    for kind in target.checks or []:
        db.add(
            CheckSchedule(
                target_id=target.id,
                kind=kind,
                next_at=now,
                claimed_until=None,
            )
        )

    db.commit()
    # Przy optimizer_enabled nowy cel od razu dostaje interwał z optymalizatora.
    run_if_enabled(db, "nowy cel")
    db.refresh(target)
    return target


@router.get("/", response_model=list[TargetResponse])
def get_targets(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    return db.query(Target).order_by(Target.created_at).offset(skip).limit(limit).all()


@router.get("/{id}", response_model=TargetResponse)
def get_target(id: UUID, db: Session = Depends(get_db)):
    return _get_target_or_404(id, db)


@router.patch("/{id}", response_model=TargetResponse)
def update_target(id: UUID, target_in: TargetUpdate, db: Session = Depends(get_db)):
    target = _get_target_or_404(id, db)

    changes = target_in.model_dump(exclude_unset=True)
    current = {field: getattr(target, field) for field in TargetCreate.model_fields}
    try:
        # Część pól zależy od siebie (url i protocol, widełki, checks), więc sprawdzamy cały cel
        # po zmianie. Bez podanego checks lista zostaje, a gdy przestaje pasować do nowego
        # protokołu lub adresu, zmiana daje 422 (docs/api.md, pole checks).
        merged = TargetCreate(**(current | changes))
    except ValidationError as exc:
        errors = exc.errors(include_url=False, include_context=False, include_input=False)
        raise RequestValidationError(errors) from None

    old_checks = list(target.checks or [])
    for field in changes:
        setattr(target, field, getattr(merged, field))

    if set(target.checks or []) != set(old_checks):
        _sync_check_schedules(target.id, old_checks, target.checks, datetime.now(UTC), db)

    db.commit()
    if MODEL_FIELDS & changes.keys():
        run_if_enabled(db, "zmiana celu")
    db.refresh(target)
    return target


@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_target(id: UUID, db: Session = Depends(get_db)):
    db.delete(_get_target_or_404(id, db))
    db.commit()
    run_if_enabled(db, "usunięcie celu")


@router.get("/{id}/results", response_model=list[CheckResultResponse])
def get_target_results(
    id: UUID,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=1000),
    since: AwareDatetime | None = Query(default=None),
    db: Session = Depends(get_db),
):
    _get_target_or_404(id, db)

    query = db.query(CheckResult).filter(CheckResult.target_id == id)
    if since:
        query = query.filter(CheckResult.checked_at >= since)

    return query.order_by(CheckResult.checked_at.desc()).offset(skip).limit(limit).all()


def _calc_uptime_percentage(target_id: UUID, window_start: datetime, db: Session) -> float | None:
    total_count = (
        db.query(func.count(CheckResult.id))
        .filter(
            CheckResult.target_id == target_id,
            CheckResult.checked_at >= window_start,
        )
        .scalar()
        or 0
    )

    if total_count == 0:
        return None

    ok_count = (
        db.query(func.count(CheckResult.id))
        .filter(
            CheckResult.target_id == target_id,
            CheckResult.checked_at >= window_start,
            CheckResult.ok.is_(True),
        )
        .scalar()
        or 0
    )

    return round((ok_count / total_count) * 100.0, 2)


@router.get("/{id}/uptime", response_model=TargetUptimeResponse)
def get_target_uptime(id: UUID, db: Session = Depends(get_db)):
    _get_target_or_404(id, db)

    now = datetime.now(UTC)
    return TargetUptimeResponse(
        target_id=id,
        uptime_24h=_calc_uptime_percentage(id, now - timedelta(hours=24), db),
        uptime_7d=_calc_uptime_percentage(id, now - timedelta(days=7), db),
        uptime_30d=_calc_uptime_percentage(id, now - timedelta(days=30), db),
    )


@router.get("/{id}/snapshots", response_model=list[SnapshotResponse])
def get_target_snapshots(
    id: UUID,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=1000),
    kind: SnapshotKindAny | None = Query(default=None),
    changed: bool | None = Query(default=None),
    since: AwareDatetime | None = Query(default=None),
    db: Session = Depends(get_db),
):
    _get_target_or_404(id, db)

    query = db.query(Snapshot).filter(Snapshot.target_id == id)
    if kind is not None:
        query = query.filter(Snapshot.kind == kind)
    if changed is True:
        query = query.filter(Snapshot.changed.is_(True))
    elif changed is False:
        query = query.filter(Snapshot.changed.is_(False))
    if since is not None:
        query = query.filter(Snapshot.captured_at >= since)

    return query.order_by(Snapshot.captured_at.desc()).offset(skip).limit(limit).all()

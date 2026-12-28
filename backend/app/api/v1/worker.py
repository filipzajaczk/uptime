import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from pydantic import ValidationError
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.api.deps import verify_worker_token
from app.core.config import settings as app_settings
from app.core.database import get_db
from app.models.check_result import CheckResult
from app.models.check_schedule import CheckSchedule
from app.models.settings import DEFAULT_CHECK_INTERVALS
from app.models.snapshot import Snapshot
from app.models.target import Target
from app.schemas.target import ALL_CHECKS, extract_host
from app.schemas.worker import (
    WorkerAlert,
    WorkerCheckJobResponse,
    WorkerJobResponse,
    WorkerResultCreate,
    WorkerResultResponse,
    WorkerScreenshotMeta,
    WorkerSnapshotCreate,
    WorkerSnapshotResponse,
)
from app.services.settings import get_settings
from app.services.snapshots import (
    build_snapshot_alert,
    compute_snapshot_changes,
    find_previous_successful_snapshot,
)
from app.services.target_state import Alert, alert_for_result, apply_result, as_utc

router = APIRouter(prefix="/worker", tags=["worker"], dependencies=[Depends(verify_worker_token)])

CLAIM_TIME = timedelta(seconds=120)
SCREENSHOT_CLAIM_TIME = timedelta(seconds=300)
# Dopuszczalna różnica zegarów VM1 i VM3 przy dopasowaniu wyniku do rezerwacji.
CLOCK_SKEW = timedelta(seconds=30)

MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024  # 5 MB


def _alert_response(alert: Alert | None) -> WorkerAlert | None:
    return WorkerAlert.model_validate(alert) if alert else None


def _is_current_claim(target: Target, checked_at: datetime) -> bool:
    """Rezerwację założoną po rozpoczęciu sprawdzenia ma już inny worker."""
    claimed_until = as_utc(target.claimed_until)
    if claimed_until is None:
        return False
    return checked_at >= claimed_until - CLAIM_TIME - CLOCK_SKEW


def _is_current_schedule_claim(
    schedule: CheckSchedule,
    captured_at: datetime,
    claim_duration: timedelta,
) -> bool:
    claimed_until = as_utc(schedule.claimed_until)
    if claimed_until is None:
        return False
    return captured_at >= claimed_until - claim_duration - CLOCK_SKEW


def _parse_kinds(kinds_raw: str) -> list[str]:
    parts = [part.strip() for part in kinds_raw.split(",") if part.strip()]
    if not parts:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=[
                {
                    "type": "value_error",
                    "loc": ["query", "kinds"],
                    "msg": "Parametr kinds musi zawierać co najmniej jeden rodzaj kontroli",
                    "input": kinds_raw,
                }
            ],
        )
    invalid = [part for part in parts if part not in ALL_CHECKS]
    if invalid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=[
                {
                    "type": "value_error",
                    "loc": ["query", "kinds"],
                    "msg": f"Nieznany rodzaj kontroli: {', '.join(invalid)}",
                    "input": kinds_raw,
                }
            ],
        )
    return list(dict.fromkeys(parts))


def _is_valid_webp(data: bytes) -> bool:
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"


async def _read_and_validate_webp(upload: UploadFile, field_name: str) -> bytes:
    if upload.content_type and upload.content_type != "image/webp":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=[
                {
                    "type": "value_error",
                    "loc": ["body", field_name],
                    "msg": "Plik musi mieć typ MIME image/webp",
                    "input": upload.content_type,
                }
            ],
        )
    content = await upload.read(MAX_SCREENSHOT_BYTES + 1)
    if len(content) > MAX_SCREENSHOT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=[
                {
                    "type": "value_error",
                    "loc": ["body", field_name],
                    "msg": "Rozmiar pliku WebP nie może przekraczać 5 MB",
                    "input": len(content),
                }
            ],
        )
    if not _is_valid_webp(content):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=[
                {
                    "type": "value_error",
                    "loc": ["body", field_name],
                    "msg": "Plik nie jest poprawnym obrazem WebP",
                    "input": field_name,
                }
            ],
        )
    return content


@router.get("/jobs", response_model=list[WorkerJobResponse])
def get_jobs(
    limit: int = Query(default=10, ge=1, le=100),
    db: Session = Depends(get_db),
):
    now = datetime.now(UTC)

    # SKIP LOCKED: równoległy worker dostaje inne cele. SQLite pomija tę klauzulę.
    targets = (
        db.query(Target)
        .filter(
            Target.is_active.is_(True),
            Target.next_check_at <= now,
            or_(Target.claimed_until.is_(None), Target.claimed_until < now),
        )
        .order_by(Target.next_check_at.asc())
        .with_for_update(skip_locked=True)
        .limit(limit)
        .all()
    )

    reservation_time = now + CLAIM_TIME
    jobs: list[WorkerJobResponse] = []
    for target in targets:
        target.claimed_until = reservation_time
        jobs.append(
            WorkerJobResponse(
                target_id=target.id,
                url=target.url,
                protocol=target.protocol,
                status=target.status,
                claimed_until=reservation_time,
            )
        )

    db.commit()
    return jobs


@router.post("/results", response_model=WorkerResultResponse, status_code=status.HTTP_201_CREATED)
def submit_result(
    payload: WorkerResultCreate,
    response: Response,
    db: Session = Depends(get_db),
):
    # Blokada wiersza szereguje wyniki celu, także równoległe ponowienia tego samego wyniku.
    target = db.query(Target).filter(Target.id == payload.target_id).with_for_update().first()
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cel nie istnieje",
        )

    existing_result = (
        db.query(CheckResult)
        .filter(
            CheckResult.target_id == payload.target_id,
            CheckResult.checked_at == payload.checked_at,
        )
        .first()
    )

    if existing_result:
        response.status_code = status.HTTP_200_OK
        return WorkerResultResponse(
            id=existing_result.id,
            target_id=target.id,
            next_check_at=target.next_check_at,
            alert=_alert_response(alert_for_result(db, target.id, payload.checked_at)),
        )

    result = CheckResult(
        id=uuid.uuid4(),
        target_id=payload.target_id,
        checked_at=payload.checked_at,
        ok=payload.ok,
        status_code=payload.status_code,
        response_time_ms=payload.response_time_ms,
        error_type=payload.error_type,
        error_message=payload.error_message,
    )
    db.add(result)

    if _is_current_claim(target, payload.checked_at):
        target.claimed_until = None

    # Stan zmienia tylko najnowszy wynik. Spóźniony trafia wyłącznie do historii.
    alert = None
    last_checked_at = as_utc(target.last_checked_at)
    if last_checked_at is None or payload.checked_at > last_checked_at:
        target.last_checked_at = payload.checked_at
        alert = apply_result(
            db,
            target,
            ok=payload.ok,
            confirmed=payload.confirmed,
            checked_at=payload.checked_at,
            error_type=payload.error_type,
            error_message=payload.error_message,
        )

    new_next_check = payload.checked_at + timedelta(seconds=target.check_interval_seconds)
    current_next_check = as_utc(target.next_check_at)
    if current_next_check is None or new_next_check > current_next_check:
        target.next_check_at = new_next_check

    db.commit()
    db.refresh(result)

    return WorkerResultResponse(
        id=result.id,
        target_id=target.id,
        next_check_at=target.next_check_at,
        alert=_alert_response(alert),
    )


@router.get("/checks", response_model=list[WorkerCheckJobResponse])
def get_checks(
    kinds: str = Query(
        ..., description="Rodzaje kontroli po przecinku, np. ssl,headers,content,dns,whois"
    ),
    limit: int = Query(default=10, ge=1, le=100),
    db: Session = Depends(get_db),
):
    requested_kinds = _parse_kinds(kinds)
    now = datetime.now(UTC)

    candidates = (
        db.query(CheckSchedule, Target)
        .join(Target, CheckSchedule.target_id == Target.id)
        .filter(
            Target.is_active.is_(True),
            CheckSchedule.kind.in_(requested_kinds),
            CheckSchedule.next_at <= now,
            or_(CheckSchedule.claimed_until.is_(None), CheckSchedule.claimed_until < now),
        )
        .order_by(CheckSchedule.next_at.asc())
        .with_for_update(of=CheckSchedule, skip_locked=True)
        .limit(limit * 3)
        .all()
    )

    jobs: list[WorkerCheckJobResponse] = []
    for schedule, target in candidates:
        if len(jobs) >= limit:
            break
        enabled_checks = target.checks or []
        if schedule.kind not in enabled_checks:
            continue

        claim_duration = SCREENSHOT_CLAIM_TIME if schedule.kind == "screenshot" else CLAIM_TIME
        reservation_time = now + claim_duration
        schedule.claimed_until = reservation_time

        prev_screenshot_id: uuid.UUID | None = None
        if schedule.kind == "screenshot":
            prev_snap = (
                db.query(Snapshot)
                .filter(
                    Snapshot.target_id == target.id,
                    Snapshot.kind == "screenshot",
                    Snapshot.ok.is_(True),
                )
                .order_by(Snapshot.captured_at.desc())
                .first()
            )
            if prev_snap is not None:
                prev_screenshot_id = prev_snap.id

        jobs.append(
            WorkerCheckJobResponse(
                target_id=target.id,
                kind=schedule.kind,  # type: ignore[arg-type]
                url=target.url,
                host=extract_host(target.url, target.protocol),
                claimed_until=reservation_time,
                previous_screenshot_id=prev_screenshot_id,
            )
        )

    db.commit()
    return jobs


@router.post(
    "/snapshots", response_model=WorkerSnapshotResponse, status_code=status.HTTP_201_CREATED
)
def submit_snapshot(
    payload: WorkerSnapshotCreate,
    response: Response,
    db: Session = Depends(get_db),
):
    target = db.query(Target).filter(Target.id == payload.target_id).with_for_update().first()
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cel nie istnieje",
        )

    system_settings = get_settings(db)
    schedule = (
        db.query(CheckSchedule)
        .filter(
            CheckSchedule.target_id == payload.target_id,
            CheckSchedule.kind == payload.kind,
        )
        .with_for_update()
        .first()
    )

    existing_snapshot = (
        db.query(Snapshot)
        .filter(
            Snapshot.target_id == payload.target_id,
            Snapshot.kind == payload.kind,
            Snapshot.captured_at == payload.captured_at,
        )
        .first()
    )

    if existing_snapshot:
        response.status_code = status.HTTP_200_OK
        alert_dict = build_snapshot_alert(db, existing_snapshot, system_settings)
        return WorkerSnapshotResponse(
            id=existing_snapshot.id,
            target_id=existing_snapshot.target_id,
            kind=existing_snapshot.kind,  # type: ignore[arg-type]
            changed=existing_snapshot.changed,
            changes=list(existing_snapshot.changes or []),
            next_at=schedule.next_at if schedule else None,
            alert=alert_dict,  # type: ignore[arg-type]
        )

    changed = False
    changes: list[str] = []

    if payload.ok:
        prev_ok = find_previous_successful_snapshot(
            db=db,
            target_id=payload.target_id,
            kind=payload.kind,
            before_captured_at=payload.captured_at,
        )
        if prev_ok is not None and prev_ok.hash != payload.hash:
            changed = True
            changes = compute_snapshot_changes(payload.kind, prev_ok.data, payload.data)

    snapshot = Snapshot(
        id=uuid.uuid4(),
        target_id=payload.target_id,
        kind=payload.kind,
        captured_at=payload.captured_at,
        ok=payload.ok,
        error_type=payload.error_type,
        error_message=payload.error_message,
        hash=payload.hash,
        data=payload.data,
        changed=changed,
        changes=changes,
    )
    db.add(snapshot)
    db.flush()

    next_at: datetime | None = None
    if schedule is not None:
        if _is_current_schedule_claim(schedule, payload.captured_at, CLAIM_TIME):
            schedule.claimed_until = None

        interval_s = (system_settings.check_intervals or {}).get(
            payload.kind,
            DEFAULT_CHECK_INTERVALS[payload.kind],
        )
        candidate_next_at = payload.captured_at + timedelta(seconds=int(interval_s))
        current_next_at = as_utc(schedule.next_at)
        if current_next_at is None or candidate_next_at > current_next_at:
            schedule.next_at = candidate_next_at
        next_at = schedule.next_at

    alert_dict = build_snapshot_alert(db, snapshot, system_settings)

    db.commit()
    db.refresh(snapshot)

    return WorkerSnapshotResponse(
        id=snapshot.id,
        target_id=snapshot.target_id,
        kind=snapshot.kind,  # type: ignore[arg-type]
        changed=snapshot.changed,
        changes=list(snapshot.changes or []),
        next_at=next_at,
        alert=alert_dict,  # type: ignore[arg-type]
    )


@router.post(
    "/screenshots", response_model=WorkerSnapshotResponse, status_code=status.HTTP_201_CREATED
)
async def submit_screenshot(
    response: Response,
    meta: str = Form(..., description="JSON z metadanymi zrzutu ekranu"),
    image: UploadFile | None = File(default=None),
    diff: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
):
    try:
        parsed_meta = WorkerScreenshotMeta.model_validate_json(meta)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.errors(),
        ) from exc

    image_bytes: bytes | None = None
    diff_bytes: bytes | None = None

    if parsed_meta.ok:
        if image is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=[
                    {
                        "type": "missing",
                        "loc": ["body", "image"],
                        "msg": "Część image jest wymagana przy ok: true",
                        "input": None,
                    }
                ],
            )
        image_bytes = await _read_and_validate_webp(image, "image")
        if diff is not None:
            diff_bytes = await _read_and_validate_webp(diff, "diff")
    elif image is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=[
                {
                    "type": "value_error",
                    "loc": ["body", "image"],
                    "msg": "Część image nie może być przesyłana przy ok: false",
                    "input": "image",
                }
            ],
        )

    target = db.query(Target).filter(Target.id == parsed_meta.target_id).with_for_update().first()
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cel nie istnieje",
        )

    system_settings = get_settings(db)
    schedule = (
        db.query(CheckSchedule)
        .filter(
            CheckSchedule.target_id == parsed_meta.target_id,
            CheckSchedule.kind == "screenshot",
        )
        .with_for_update()
        .first()
    )

    existing_snapshot = (
        db.query(Snapshot)
        .filter(
            Snapshot.target_id == parsed_meta.target_id,
            Snapshot.kind == "screenshot",
            Snapshot.captured_at == parsed_meta.captured_at,
        )
        .first()
    )

    if existing_snapshot:
        response.status_code = status.HTTP_200_OK
        return WorkerSnapshotResponse(
            id=existing_snapshot.id,
            target_id=existing_snapshot.target_id,
            kind="screenshot",
            changed=existing_snapshot.changed,
            changes=list(existing_snapshot.changes or []),
            next_at=schedule.next_at if schedule else None,
            alert=None,
        )

    snapshot_id = uuid.uuid4()
    file_path_str: str | None = None
    diff_path_str: str | None = None
    snapshot_data: dict | None = None
    changed = False
    changes: list[str] = []

    if parsed_meta.ok and image_bytes is not None:
        screenshots_dir = Path(app_settings.SCREENSHOTS_DIR)
        screenshots_dir.mkdir(parents=True, exist_ok=True)

        image_file = screenshots_dir / f"{snapshot_id}.webp"
        image_file.write_bytes(image_bytes)
        file_path_str = str(image_file)

        diff_url: str | None = None
        if diff_bytes is not None:
            diff_file = screenshots_dir / f"{snapshot_id}_diff.webp"
            diff_file.write_bytes(diff_bytes)
            diff_path_str = str(diff_file)
            diff_url = f"{app_settings.API_V1_STR}/screenshots/{snapshot_id}/diff.webp"

        snapshot_data = {
            "width": parsed_meta.width,
            "height": parsed_meta.height,
            "diff_percent": parsed_meta.diff_percent,
            "image_url": f"{app_settings.API_V1_STR}/screenshots/{snapshot_id}.webp",
            "diff_url": diff_url,
        }

        if (
            parsed_meta.diff_percent is not None
            and parsed_meta.diff_percent >= system_settings.screenshot_diff_threshold
        ):
            changed = True
            # Format z docs/api.md: przecinek dziesiętny i spacja przed %, np. „12,4 %”.
            percent = f"{parsed_meta.diff_percent:.1f}".replace(".", ",")
            changes = [f"różnica obrazu: {percent} %"]

    snapshot = Snapshot(
        id=snapshot_id,
        target_id=parsed_meta.target_id,
        kind="screenshot",
        captured_at=parsed_meta.captured_at,
        ok=parsed_meta.ok,
        error_type=parsed_meta.error_type,
        error_message=parsed_meta.error_message,
        hash=parsed_meta.hash,
        data=snapshot_data,
        changed=changed,
        changes=changes,
        file_path=file_path_str,
        diff_path=diff_path_str,
    )
    db.add(snapshot)

    next_at: datetime | None = None
    if schedule is not None:
        if _is_current_schedule_claim(schedule, parsed_meta.captured_at, SCREENSHOT_CLAIM_TIME):
            schedule.claimed_until = None

        interval_s = (system_settings.check_intervals or {}).get(
            "screenshot",
            DEFAULT_CHECK_INTERVALS["screenshot"],
        )
        candidate_next_at = parsed_meta.captured_at + timedelta(seconds=int(interval_s))
        current_next_at = as_utc(schedule.next_at)
        if current_next_at is None or candidate_next_at > current_next_at:
            schedule.next_at = candidate_next_at
        next_at = schedule.next_at

    db.commit()
    db.refresh(snapshot)

    return WorkerSnapshotResponse(
        id=snapshot.id,
        target_id=snapshot.target_id,
        kind="screenshot",
        changed=snapshot.changed,
        changes=list(snapshot.changes or []),
        next_at=next_at,
        alert=None,
    )

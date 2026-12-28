from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from pydantic import AwareDatetime
from sqlalchemy import and_, func
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.core.database import get_db
from app.models.snapshot import Snapshot
from app.models.target import Target
from app.schemas.snapshot import CertificateResponse, ChangeResponse, SnapshotKindAny
from app.services.target_state import as_utc

changes_router = APIRouter(prefix="/changes", tags=["changes"])
certificates_router = APIRouter(prefix="/certificates", tags=["certificates"])
screenshots_router = APIRouter(prefix="/screenshots", tags=["screenshots"])


@changes_router.get("", response_model=list[ChangeResponse])
def get_changes(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=1000),
    kind: SnapshotKindAny | None = Query(default=None),
    target_id: UUID | None = Query(default=None),
    since: AwareDatetime | None = Query(default=None),
    db: Session = Depends(get_db),
):
    query = (
        db.query(Snapshot).options(joinedload(Snapshot.target)).filter(Snapshot.changed.is_(True))
    )

    if kind is not None:
        query = query.filter(Snapshot.kind == kind)
    if target_id is not None:
        query = query.filter(Snapshot.target_id == target_id)
    if since is not None:
        query = query.filter(Snapshot.captured_at >= since)

    snapshots = query.order_by(Snapshot.captured_at.desc()).offset(skip).limit(limit).all()

    return [
        ChangeResponse(
            id=snap.id,
            target_id=snap.target_id,
            target_name=snap.target.name,
            kind=snap.kind,  # type: ignore[arg-type]
            captured_at=snap.captured_at,
            ok=snap.ok,
            error_type=snap.error_type,
            error_message=snap.error_message,
            hash=snap.hash,
            data=snap.data,
            changed=snap.changed,
            changes=list(snap.changes or []),
        )
        for snap in snapshots
    ]


@certificates_router.get("", response_model=list[CertificateResponse])
def get_certificates(
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    # Najnowsza udana migawka ssl każdego aktywnego celu, wybrana w bazie: historia ssl rośnie
    # z każdą kontrolą, a panel potrzebuje tylko ostatniego certyfikatu.
    ssl_ok = and_(Snapshot.kind == "ssl", Snapshot.ok.is_(True))
    latest = (
        db.query(
            Snapshot.target_id.label("target_id"),
            func.max(Snapshot.captured_at).label("captured_at"),
        )
        .join(Target, Target.id == Snapshot.target_id)
        .filter(Target.is_active.is_(True), ssl_ok)
        .group_by(Snapshot.target_id)
        .subquery()
    )
    rows = (
        db.query(Snapshot, Target.name)
        .join(
            latest,
            and_(
                Snapshot.target_id == latest.c.target_id,
                Snapshot.captured_at == latest.c.captured_at,
            ),
        )
        .join(Target, Target.id == Snapshot.target_id)
        .filter(ssl_ok)
        .all()
    )

    now = datetime.now(UTC)
    certificates: list[CertificateResponse] = []

    for snap, target_name in rows:
        data = snap.data or {}
        raw_not_after = data.get("not_after")
        if not raw_not_after:
            continue
        try:
            not_after_dt = as_utc(datetime.fromisoformat(raw_not_after))
        except ValueError:
            continue
        if not_after_dt is None:
            continue

        days_left = int((not_after_dt - now).total_seconds() // 86400)
        certificates.append(
            CertificateResponse(
                target_id=snap.target_id,
                target_name=target_name,
                snapshot_id=snap.id,
                captured_at=snap.captured_at,
                issuer=str(data.get("issuer") or ""),
                subject=str(data.get("subject") or ""),
                not_after=not_after_dt,
                days_left=days_left,
                trusted=bool(data.get("trusted", False)),
            )
        )

    certificates.sort(key=lambda item: item.not_after)
    return certificates[:limit]


def _resolve_screenshot_file(
    id: UUID,
    db: Session,
    *,
    is_diff: bool,
) -> Path:
    snap = db.query(Snapshot).filter(Snapshot.id == id, Snapshot.kind == "screenshot").first()
    if snap is not None:
        raw_path = snap.diff_path if is_diff else snap.file_path
        if raw_path:
            candidate = Path(raw_path)
            if candidate.is_file():
                return candidate

    suffix = f"{id}_diff.webp" if is_diff else f"{id}.webp"
    fallback = Path(settings.SCREENSHOTS_DIR) / suffix
    if fallback.is_file():
        return fallback

    detail = "Obraz różnicy nie istnieje" if is_diff else "Zrzut ekranu nie istnieje"
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


@screenshots_router.get("/{id}.webp")
def get_screenshot_image(id: UUID, db: Session = Depends(get_db)):
    file_path = _resolve_screenshot_file(id, db, is_diff=False)
    return FileResponse(path=file_path, media_type="image/webp")


@screenshots_router.get("/{id}/diff.webp")
def get_screenshot_diff(id: UUID, db: Session = Depends(get_db)):
    file_path = _resolve_screenshot_file(id, db, is_diff=True)
    return FileResponse(path=file_path, media_type="image/webp")

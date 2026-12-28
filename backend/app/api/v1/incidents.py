from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.models.incident import Incident
from app.schemas.incident import IncidentResponse

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.get("", response_model=list[IncidentResponse])
def get_incidents(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=1000),
    target_id: UUID | None = Query(default=None),
    open: bool | None = Query(default=None),
    since: AwareDatetime | None = Query(default=None),
    db: Session = Depends(get_db),
):
    query = db.query(Incident).options(joinedload(Incident.target))

    if target_id is not None:
        query = query.filter(Incident.target_id == target_id)
    if open is True:
        query = query.filter(Incident.resolved_at.is_(None))
    elif open is False:
        query = query.filter(Incident.resolved_at.is_not(None))
    if since is not None:
        query = query.filter(Incident.started_at >= since)

    incidents = query.order_by(Incident.started_at.desc()).offset(skip).limit(limit).all()
    # target_id jest NOT NULL z ON DELETE CASCADE, więc awaria zawsze ma cel.
    return [
        IncidentResponse(
            id=inc.id,
            target_id=inc.target_id,
            target_name=inc.target.name,
            error_type=inc.error_type,
            cause=inc.cause,
            started_at=inc.started_at,
            resolved_at=inc.resolved_at,
            downtime_seconds=inc.downtime_seconds,
        )
        for inc in incidents
    ]

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class IncidentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    target_id: UUID
    target_name: str
    error_type: str | None = None
    cause: str | None = None
    started_at: datetime
    resolved_at: datetime | None = None
    downtime_seconds: int | None = None

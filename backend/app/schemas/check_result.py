from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class CheckResultResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    target_id: UUID
    checked_at: datetime
    ok: bool
    status_code: int | None = None
    response_time_ms: float | None = None
    error_type: str | None = None
    error_message: str | None = None

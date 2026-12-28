from uuid import UUID

from pydantic import BaseModel, ConfigDict


class TargetUptimeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    target_id: UUID
    uptime_24h: float | None = None
    uptime_7d: float | None = None
    uptime_30d: float | None = None

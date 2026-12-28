from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.schemas.settings import UtcDatetime

# Ten sam przykład co tests/contract/optimizer_run_response.json (zgodność sprawdza test).
# Przykład liczbowy z założeń: wagi 5 i 1, interwały 15 s i 60 s, budżet 5 sprawdzeń na minutę.
OPTIMIZER_RUN_EXAMPLE = {
    "run_at": "2026-11-05T12:00:00Z",
    "method": "solver",
    "applied": True,
    "budget_per_minute": 5,
    "budget_used": 5.0,
    "objective": 135.0,
    "assignments": [
        {
            "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
            "target_name": "Example",
            "weight": 5,
            "interval_seconds": 15,
            "previous_interval_seconds": 60,
        },
        {
            "target_id": "7a1b2c3d-4e5f-4061-8728-394a5b6c7d8e",
            "target_name": "Strona drugorzędna",
            "weight": 1,
            "interval_seconds": 60,
            "previous_interval_seconds": 60,
        },
    ],
}


class OptimizerRunRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"apply": True}]})

    apply: bool
    """false: tylko podgląd wyniku, true: zapis check_interval_seconds celów."""


class OptimizerAssignment(BaseModel):
    target_id: UUID
    target_name: str
    weight: int
    interval_seconds: int
    previous_interval_seconds: int


class OptimizerRunResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True, json_schema_extra={"examples": [OPTIMIZER_RUN_EXAMPLE]}
    )

    run_at: UtcDatetime
    method: Literal["solver", "heuristic"]
    applied: bool
    budget_per_minute: int
    budget_used: float
    objective: float
    assignments: list[OptimizerAssignment]

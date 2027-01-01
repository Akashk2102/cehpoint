import uuid
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class JobName(StrEnum):
    # In the order they should run: nothing expired is weakened or summarised.
    EXPIRY = "expiry"
    DECAY = "decay"
    CONSOLIDATION = "consolidation"


class JobReport(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "job": "decay",
                    "ran_at": "2026-12-29T02:00:00Z",
                    "duration_ms": 42.5,
                    "counts": {
                        "memories_checked": 597,
                        "strength_changed": 301,
                        "protected_by_importance": 118,
                    },
                }
            ]
        }
    )

    job: JobName
    ran_at: datetime
    duration_ms: float
    counts: dict[str, int]


class JobRunInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_name: JobName
    trigger_type: Literal["manual", "automatic"]
    actor: str
    status: Literal["running", "completed", "failed"]
    started_at: datetime
    finished_at: datetime | None
    duration_ms: float | None
    counts: dict[str, int]
    error: str | None = Field(description="The kind of error. Its full trace is in the log.")

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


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

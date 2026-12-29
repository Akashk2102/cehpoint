from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_DAYS = 36_500


class PolicyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    category: str
    description: str
    ttl_days: int = Field(description="Days a memory is kept, from when it happened.")
    half_life_days: float = Field(description="Days until recency halves. Also slows decay.")
    auto_delete: bool = Field(
        description="Whether the expiry job deletes expired memories. If off, they are only hidden."
    )
    auto_consolidate: bool = Field(
        description="Whether old, related memories are merged into summaries."
    )
    replace_outdated: bool = Field(
        description="Whether a newer fact can replace an older one in this category."
    )
    updated_at: datetime


class PolicyUpdate(BaseModel):
    """Send only what should change."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"examples": [{"ttl_days": 90, "half_life_days": 30}]}
    )

    ttl_days: int | None = Field(None, ge=1, le=MAX_DAYS)
    half_life_days: float | None = Field(None, gt=0, le=MAX_DAYS)
    auto_delete: bool | None = None
    auto_consolidate: bool | None = None
    replace_outdated: bool | None = None

    @model_validator(mode="after")
    def has_real_changes(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("send at least one setting to change")
        if any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("settings cannot be null")
        return self

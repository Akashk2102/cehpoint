from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.jobs import JobRunInfo


class DatabaseStatus(BaseModel):
    status: Literal["ok", "unavailable"]
    pgvector_version: str | None
    schema_version: str | None
    expected_schema_version: str
    schema_up_to_date: bool


class EmbeddingStatus(BaseModel):
    model: str
    dimensions: int
    ready: bool = Field(description="Whether the model embedded a test word just now.")


class SchedulerStatus(BaseModel):
    interval_hours: float
    last_run_at: datetime | None = Field(description="The latest job the scheduler started.")
    state: Literal["on_time", "late", "not_seen"]


class StoredCounts(BaseModel):
    people: int
    events: int
    summaries: int


class KeyCounts(BaseModel):
    active: int
    expired: int
    revoked: int


class RateLimitInfo(BaseModel):
    writes_per_minute: int
    recalls_per_minute: int
    sign_ins_per_minute: int


class SystemStatus(BaseModel):
    version: str
    checked_at: datetime
    database: DatabaseStatus
    embedding: EmbeddingStatus
    rate_limits: RateLimitInfo
    # These are empty when the database cannot be reached.
    scheduler: SchedulerStatus | None
    stored: StoredCounts | None
    api_keys: KeyCounts | None
    recent_jobs: list[JobRunInfo]

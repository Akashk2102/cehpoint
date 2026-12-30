import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class SubjectOverview(BaseModel):
    id: uuid.UUID
    subject_ref: str
    display_name: str | None
    created_at: datetime
    active_events: int
    superseded_events: int
    summaries: int
    last_event_at: datetime | None


class SubjectPage(BaseModel):
    total: int
    items: list[SubjectOverview]


class EventStatus(StrEnum):
    ALL = "all"
    ACTIVE = "active"
    SUPERSEDED = "superseded"


class StoredEvent(BaseModel):
    id: uuid.UUID
    category: str
    content: str
    fact_key: str | None
    session_id: str | None
    source: str
    importance: float
    strength: float
    occurred_at: datetime
    expires_at: datetime | None
    expired: bool = Field(description="Past its limit: hidden from recall, but not yet deleted.")
    superseded: bool
    superseded_by_event_id: uuid.UUID | None
    superseded_reason: Literal["fact_key", "similar_text"] | None
    summary_ids: list[uuid.UUID] = Field(description="Summaries made from this event.")


class StoredSummary(BaseModel):
    id: uuid.UUID
    category: str
    summary_text: str
    summarizer: str
    importance: float
    strength: float
    occurred_at: datetime
    expires_at: datetime | None
    source_event_ids: list[uuid.UUID]


class SubjectMemories(BaseModel):
    subject: SubjectOverview
    total_events: int = Field(description="Events matching the filter, across all pages.")
    events: list[StoredEvent]
    summaries: list[StoredSummary]


class AuditTrigger(StrEnum):
    MANUAL = "manual"
    AUTOMATIC = "automatic"
    ERASURE = "erasure"


class AuditEntry(BaseModel):
    id: int
    created_at: datetime
    action: str
    trigger_type: AuditTrigger
    actor: str
    subject_id: uuid.UUID | None
    details: dict[str, Any]


class AuditPage(BaseModel):
    items: list[AuditEntry]
    next_before_id: int | None = Field(
        description="Send this as before_id to get older entries. Empty on the last page."
    )

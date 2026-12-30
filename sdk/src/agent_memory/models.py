"""What the service returns. Unknown fields are ignored, so newer services keep working."""

import hashlib
import json
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    database: Literal["ok", "unavailable"]
    schema_version: str | None
    pgvector_version: str | None
    embedding_model: str


class SavedEvent(BaseModel):
    event_id: UUID
    subject_id: UUID
    category: str
    occurred_at: datetime
    expires_at: datetime | None
    superseded_event_ids: list[UUID]
    superseded_by_event_id: UUID | None


class ScoreWeights(BaseModel):
    """Must add up to 1. The service checks this."""

    meaning: float
    recency: float
    importance: float
    strength: float = 0


class ScoreParts(BaseModel):
    meaning: float
    recency: float
    importance: float
    strength: float
    combined_score: float


class Memory(BaseModel):
    memory_type: Literal["event", "summary"]
    event_id: UUID | None
    summary_id: UUID | None
    source_event_ids: list[UUID]
    category: str
    content: str
    metadata: dict[str, Any]
    source: str
    session_id: str | None
    occurred_at: datetime
    expires_at: datetime | None
    superseded: bool
    superseded_by_event_id: UUID | None
    superseded_reason: str | None
    matched_through_event_id: UUID | None
    scores: ScoreParts


class RecallResult(BaseModel):
    subject_id: UUID
    weights: ScoreWeights
    results: list[Memory]


class Policy(BaseModel):
    category: str
    description: str
    ttl_days: int
    half_life_days: float
    auto_delete: bool
    auto_consolidate: bool
    replace_outdated: bool
    updated_at: datetime


class DeletionCertificate(BaseModel):
    id: UUID
    erasure_request_id: UUID
    subject_fingerprint: str
    events_deleted: int
    embeddings_deleted: int
    summaries_deleted: int
    # Kept as text, because the hash covers it exactly as the service wrote it.
    issued_at: str
    content_hash: str
    hash_matches: bool

    def verify(self) -> bool:
        """Work the hash out again here, without relying on the service's own answer.

        This shows that the certificate was not damaged or edited carelessly. Someone who edits it
        and also recalculates the hash is only caught by comparing it with the service's copy.
        """
        facts = self.model_dump(mode="json", exclude={"content_hash", "hash_matches"})
        text = json.dumps(facts, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(text.encode()).hexdigest() == self.content_hash


class Erasure(BaseModel):
    id: UUID
    status: Literal["pending", "completed", "failed"]
    subject_fingerprint: str
    requested_by: str
    reason: str | None
    requested_at: datetime
    completed_at: datetime | None
    certificate: DeletionCertificate | None


class ErasurePage(BaseModel):
    total: int
    items: list[Erasure]

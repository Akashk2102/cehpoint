import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)

from app.schemas.examples import (
    RECALL_EXAMPLES,
    RECALLED_EXAMPLE,
    SAVE_EXAMPLES,
    SAVED_EXAMPLE,
)


def examples(*values: dict[str, JsonValue]) -> dict[str, list[dict[str, JsonValue]]]:
    return {"examples": list(values)}


MAX_CONTENT_CHARS = 2000
MAX_METADATA_BYTES = 8000
CLOCK_SKEW = timedelta(minutes=5)


def no_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("must not contain NUL characters")
    return value


def storable_metadata(value: dict[str, JsonValue]) -> dict[str, JsonValue]:
    try:
        encoded = json.dumps(value, allow_nan=False)
        size = len(json.dumps(value, ensure_ascii=False).encode("utf-8"))
    except ValueError as error:
        raise ValueError("must be plain JSON with valid text and finite numbers") from error
    if size > MAX_METADATA_BYTES:
        raise ValueError(f"must be at most {MAX_METADATA_BYTES} bytes as JSON")
    if "\\u0000" in encoded:
        raise ValueError("must not contain NUL characters")
    return value


def not_in_future(value: datetime) -> datetime:
    if value > datetime.now(UTC) + CLOCK_SKEW:
        raise ValueError("must not be in the future")
    return value


def text_field(max_length: int):
    return Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length),
        AfterValidator(no_nul),
    ]


SubjectRef = text_field(200)
Name = text_field(200)
Category = text_field(50)
Source = text_field(100)
Content = text_field(MAX_CONTENT_CHARS)
FactKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]+$", max_length=100)]


class EventCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra=examples(*(item["value"] for item in SAVE_EXAMPLES.values())),
    )

    subject_ref: SubjectRef = Field(description="Your own id for the person, such as a client id.")
    subject_name: Name | None = Field(
        None, description="Saved only the first time this person is seen."
    )
    category: Category = Field(description="Decides how long the memory is kept.")
    content: Content = Field(description="The fact or message to remember.")
    metadata: Annotated[dict[str, JsonValue], AfterValidator(storable_metadata)] = Field(
        default_factory=dict
    )
    source: Source = Field("api", description="Where it came from, such as chat or email.")
    session_id: Name | None = None
    fact_key: FactKey | None = Field(
        None,
        description="Your name for the fact, such as preferred_language. A newer event with the "
        "same key and category always replaces the older one.",
    )
    importance: float = Field(0.5, ge=0, le=1, description="0 is trivial, 1 is critical.")
    occurred_at: Annotated[AwareDatetime, AfterValidator(not_in_future)] | None = Field(
        None, description="When it happened, with a time zone. Defaults to now."
    )


class EventCreated(BaseModel):
    model_config = ConfigDict(json_schema_extra=examples(SAVED_EXAMPLE))

    event_id: uuid.UUID
    subject_id: uuid.UUID
    category: str
    occurred_at: datetime
    expires_at: datetime | None
    superseded_event_ids: list[uuid.UUID] = Field(
        description="Older events that this one replaced as the current version."
    )
    superseded_by_event_id: uuid.UUID | None = Field(
        description="Set when a newer version of this fact was already stored."
    )


class ScoreWeights(BaseModel):
    """How much each part counts towards the combined score. Must add up to 1."""

    model_config = ConfigDict(extra="forbid")

    meaning: float = Field(ge=0, le=1)
    recency: float = Field(ge=0, le=1)
    importance: float = Field(ge=0, le=1)
    strength: float = Field(0, ge=0, le=1)

    @model_validator(mode="after")
    def add_up_to_one(self) -> Self:
        total = self.meaning + self.recency + self.importance + self.strength
        if abs(total - 1) > 1e-6:
            raise ValueError(f"the weights must add up to 1, but add up to {total:g}")
        return self


class RecallRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra=examples(*(item["value"] for item in RECALL_EXAMPLES.values())),
    )

    subject_ref: SubjectRef
    query: Content
    categories: list[Category] | None = Field(None, min_length=1, max_length=20)
    limit: int = Field(5, ge=1, le=50)
    include_superseded: bool = Field(
        True, description="Whether to also return older facts that a newer one replaced."
    )
    weights: ScoreWeights | None = Field(
        None, description="Replaces the service's default weights for this request only."
    )


class ScoreParts(BaseModel):
    """Every part is between 0 and 1."""

    meaning: float = Field(
        description="How close the memory, or an older version it replaced, is to the question."
    )
    recency: float = Field(description="1 when new, halving once per half-life of its category.")
    importance: float = Field(description="The importance given when the memory was saved.")
    strength: float = Field(description="1 at first, lowered over time by the decay job.")
    combined_score: float = Field(description="Weighted sum of the four parts.")


class RecalledMemory(BaseModel):
    memory_type: Literal["event", "summary"]
    event_id: uuid.UUID | None = Field(description="Set when memory_type is event.")
    summary_id: uuid.UUID | None = Field(description="Set when memory_type is summary.")
    source_event_ids: list[uuid.UUID] = Field(
        description="Every event this memory comes from. For an event, its own id."
    )
    category: str
    content: str
    metadata: dict[str, JsonValue]
    source: str
    session_id: str | None
    occurred_at: datetime
    expires_at: datetime | None
    superseded: bool = Field(description="True when a newer fact replaced this one.")
    superseded_by_event_id: uuid.UUID | None
    superseded_reason: Literal["fact_key", "similar_text"] | None = Field(
        description="fact_key is certain. similar_text is a guess based on the wording."
    )
    matched_through_event_id: uuid.UUID | None = Field(
        description="The older version whose wording matched the question better, if any. "
        "Its meaning score is used."
    )
    scores: ScoreParts


class RecallResponse(BaseModel):
    model_config = ConfigDict(json_schema_extra=examples(RECALLED_EXAMPLE))

    subject_id: uuid.UUID
    weights: ScoreWeights
    results: list[RecalledMemory]

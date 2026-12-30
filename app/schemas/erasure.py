import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

from app.schemas.memory import Name, SubjectRef


def exact_utc(value: datetime) -> str:
    """One fixed format, because the certificate hash covers this exact text."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class ErasureReason(StrEnum):
    # A fixed list instead of free text, so the permanent record cannot hold personal details.
    SUBJECT_REQUEST = "subject_request"
    CONSENT_WITHDRAWN = "consent_withdrawn"
    PURPOSE_COMPLETED = "purpose_completed"
    TEST_DATA = "test_data"


class ErasureCreate(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "subject_ref": "client-501",
                    "requested_by": "privacy desk",
                    "reason": "subject_request",
                }
            ]
        },
    )

    subject_ref: SubjectRef = Field(description="The person to forget. This cannot be undone.")
    requested_by: Name = Field(
        description="Who handled the request, such as a team or role. This is kept permanently, "
        "so the person's own name or id is refused."
    )
    reason: ErasureReason = ErasureReason.SUBJECT_REQUEST


class CertificateFacts(BaseModel):
    """The part of a certificate that its content_hash covers."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    erasure_request_id: uuid.UUID
    subject_fingerprint: str = Field(
        description="A keyed hash of the subject_ref. It does not reveal who the person was."
    )
    events_deleted: int
    embeddings_deleted: int
    summaries_deleted: int
    issued_at: Annotated[datetime, PlainSerializer(exact_utc, return_type=str)]


class CertificateResponse(CertificateFacts):
    content_hash: str = Field(
        description="SHA-256 of this certificate's other fields, as JSON with sorted keys and no "
        "spaces. hash_matches is not part of it."
    )
    hash_matches: bool = Field(description="Whether the stored certificate still matches its hash.")


class ErasureResponse(BaseModel):
    id: uuid.UUID
    status: Literal["pending", "completed", "failed"]
    subject_fingerprint: str
    requested_by: str
    reason: str | None
    requested_at: datetime
    completed_at: datetime | None
    certificate: CertificateResponse | None = Field(
        description="Empty when the erasure failed. In that case nothing was deleted."
    )


class ErasurePage(BaseModel):
    total: int
    items: list[ErasureResponse]

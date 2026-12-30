"""Forgetting a person completely, and proving it."""

import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Select, delete, func, or_, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import (
    ErasureNotFoundError,
    IdentifyingRequesterError,
    SubjectNotFoundError,
)
from app.db.session import SessionFactory
from app.models import (
    AuditLog,
    DeletionCertificate,
    Embedding,
    ErasureRequest,
    Event,
    MemorySummary,
    Subject,
    SummarySourceLink,
)
from app.schemas.erasure import ErasureCreate
from app.services.certificates import content_hash, fingerprint

# A job or a policy change can lock the same rows in another order. PostgreSQL then cancels one of
# the two, and simply starting again is safe because nothing was changed.
MAX_ATTEMPTS = 3
DEADLOCK = "40P01"
logger = logging.getLogger(__name__)


class ErasureIncompleteError(Exception):
    """Something about the person was still stored. The whole erasure is rolled back."""


@dataclass(frozen=True)
class Erasure:
    request: ErasureRequest
    certificate: DeletionCertificate | None


@dataclass(frozen=True)
class Deleted:
    events: int
    embeddings: int
    summaries: int
    source_links: int


class ErasureService:
    def __init__(self, sessions: SessionFactory, fingerprint_key: str) -> None:
        self._sessions = sessions
        self._key = fingerprint_key

    async def erase(self, body: ErasureCreate, actor: str) -> Erasure:
        """Delete everything about one person and issue a certificate: either all of it or none."""
        requested_at = datetime.now(UTC)
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                return await self._erase_once(body, requested_at, actor)
            except (SubjectNotFoundError, IdentifyingRequesterError):
                raise
            except Exception as error:
                deadlock = (
                    isinstance(error, DBAPIError)
                    and getattr(error.orig, "sqlstate", None) == DEADLOCK
                )
                if deadlock and attempt < MAX_ATTEMPTS:
                    continue
                logger.exception("Erasure failed and was rolled back")
                await self._record_failure(body, requested_at, actor)
                raise
        raise AssertionError("unreachable")

    async def _erase_once(self, body: ErasureCreate, requested_at: datetime, actor: str) -> Erasure:
        async with self._sessions.begin() as session:
            # Saving, consolidation and expiry take the same lock, so none can add or change
            # memories of this person while they are being erased.
            subject = await session.scalar(
                select(Subject).where(Subject.external_ref == body.subject_ref).with_for_update()
            )
            if subject is None:
                raise SubjectNotFoundError
            if _identifies(subject, body.requested_by):
                raise IdentifyingRequesterError

            deleted = await _delete_everything(session, subject.id)
            now = datetime.now(UTC)
            request = ErasureRequest(
                id=uuid.uuid4(),
                subject_id=None,
                subject_fingerprint=fingerprint(body.subject_ref, self._key),
                requested_by=body.requested_by,
                reason=body.reason,
                status="completed",
                requested_at=requested_at,
                completed_at=now,
            )
            session.add(request)
            await session.flush()
            certificate = DeletionCertificate(
                id=uuid.uuid4(),
                erasure_request_id=request.id,
                subject_fingerprint=request.subject_fingerprint,
                events_deleted=deleted.events,
                embeddings_deleted=deleted.embeddings,
                summaries_deleted=deleted.summaries,
                issued_at=now,
            )
            certificate.content_hash = content_hash(certificate)
            session.add(certificate)
            session.add(
                AuditLog(
                    action="subject.erased",
                    trigger_type="erasure",
                    actor=actor,
                    # Left empty, so this entry cannot be tied to the person's older entries.
                    subject_id=None,
                    details={
                        "erasure_request_id": str(request.id),
                        "certificate_id": str(certificate.id),
                        "events_deleted": deleted.events,
                        "embeddings_deleted": deleted.embeddings,
                        "summaries_deleted": deleted.summaries,
                        "source_links_deleted": deleted.source_links,
                    },
                )
            )
        return Erasure(request, certificate)

    async def _record_failure(
        self, body: ErasureCreate, requested_at: datetime, actor: str
    ) -> None:
        try:
            async with self._sessions.begin() as session:
                request = ErasureRequest(
                    id=uuid.uuid4(),
                    subject_id=await session.scalar(
                        select(Subject.id).where(Subject.external_ref == body.subject_ref)
                    ),
                    subject_fingerprint=fingerprint(body.subject_ref, self._key),
                    requested_by=body.requested_by,
                    reason=body.reason,
                    status="failed",
                    requested_at=requested_at,
                )
                session.add_all(
                    [
                        request,
                        AuditLog(
                            action="subject.erasure_failed",
                            trigger_type="erasure",
                            actor=actor,
                            details={"erasure_request_id": str(request.id)},
                        ),
                    ]
                )
        except Exception:
            # The database may be the reason the erasure failed. The caller still gets that error.
            logger.exception("The failed erasure could not be recorded")

    async def get(self, erasure_id: uuid.UUID) -> Erasure:
        async with self._sessions() as session:
            row = (
                await session.execute(_with_certificate().where(ErasureRequest.id == erasure_id))
            ).first()
        if row is None:
            raise ErasureNotFoundError
        return Erasure(*row)

    async def list(
        self, *, subject_ref: str | None, limit: int, offset: int
    ) -> tuple[int, Sequence[Erasure]]:
        condition = (
            ErasureRequest.subject_fingerprint == fingerprint(subject_ref, self._key)
            if subject_ref
            else True
        )
        async with self._sessions() as session:
            total = await session.scalar(
                select(func.count()).select_from(ErasureRequest).where(condition)
            )
            rows = await session.execute(
                _with_certificate()
                .where(condition)
                .order_by(ErasureRequest.requested_at.desc(), ErasureRequest.id)
                .limit(limit)
                .offset(offset)
            )
            return total, [Erasure(*row) for row in rows]


def _with_certificate() -> Select:
    return select(ErasureRequest, DeletionCertificate).outerjoin(
        DeletionCertificate, DeletionCertificate.erasure_request_id == ErasureRequest.id
    )


def _identifies(subject: Subject, note: str) -> bool:
    """Whether the permanent note contains the person's id or name as a whole word."""
    return any(
        re.search(rf"(?<!\w){re.escape(known)}(?!\w)", note, re.IGNORECASE)
        for known in (subject.external_ref, subject.display_name)
        if known
    )


async def _delete_everything(session: AsyncSession, subject_id: uuid.UUID) -> Deleted:
    # Follow the source links from the events to every text derived from them. Reading the
    # summaries by person as well catches one that has lost its links.
    events = select(Event.id).where(Event.subject_id == subject_id)
    derived = select(SummarySourceLink.summary_id).where(SummarySourceLink.event_id.in_(events))
    summary_ids = list(
        await session.scalars(
            select(MemorySummary.id).where(
                or_(MemorySummary.id.in_(derived), MemorySummary.subject_id == subject_id)
            )
        )
    )

    async def remove(statement) -> int:
        result = await session.execute(statement.execution_options(synchronize_session=False))
        return result.rowcount

    # Each step is explicit, although foreign keys would cascade, so that the counts are exact.
    deleted = Deleted(
        embeddings=await remove(
            delete(Embedding).where(
                or_(Embedding.subject_id == subject_id, Embedding.summary_id.in_(summary_ids))
            )
        ),
        source_links=await remove(
            delete(SummarySourceLink).where(
                or_(
                    SummarySourceLink.subject_id == subject_id,
                    SummarySourceLink.summary_id.in_(summary_ids),
                )
            )
        ),
        summaries=await remove(delete(MemorySummary).where(MemorySummary.id.in_(summary_ids))),
        events=await remove(delete(Event).where(Event.subject_id == subject_id)),
    )
    await remove(delete(Subject).where(Subject.id == subject_id))

    for model in (Event, Embedding, MemorySummary, SummarySourceLink):
        left = await session.scalar(
            select(func.count()).select_from(model).where(model.subject_id == subject_id)
        )
        if left:
            raise ErasureIncompleteError(f"{left} rows left in {model.__tablename__}")
    return deleted

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.dependencies import ErasureDep
from app.api.security import AnyCaller, WritingCaller
from app.schemas.erasure import (
    CertificateFacts,
    CertificateResponse,
    ErasureCreate,
    ErasurePage,
    ErasureResponse,
)
from app.schemas.memory import SubjectRef
from app.services.certificates import content_hash
from app.services.erasure import Erasure

router = APIRouter(prefix="/api/v1/erasure", tags=["erasure"])


def describe(erasure: Erasure) -> ErasureResponse:
    request, stored = erasure.request, erasure.certificate
    certificate = None
    if stored is not None:
        certificate = CertificateResponse(
            **CertificateFacts.model_validate(stored).model_dump(),
            content_hash=stored.content_hash,
            hash_matches=stored.content_hash == content_hash(stored),
        )
    return ErasureResponse(
        id=request.id,
        status=request.status,
        subject_fingerprint=request.subject_fingerprint,
        requested_by=request.requested_by,
        reason=request.reason,
        requested_at=request.requested_at,
        completed_at=request.completed_at,
        certificate=certificate,
    )


@router.post("", status_code=status.HTTP_201_CREATED, summary="Permanently forget a person")
async def erase(body: ErasureCreate, service: ErasureDep, caller: WritingCaller) -> ErasureResponse:
    """Deletes the person and all their events, embeddings, summaries and source links in one
    transaction, then issues a Deletion Certificate. **This cannot be undone.** If any step fails,
    nothing is deleted."""
    return describe(await service.erase(body, actor=caller.actor))


@router.get("", summary="List past erasures, newest first")
async def list_erasures(
    service: ErasureDep,
    _: AnyCaller,
    subject_ref: Annotated[
        SubjectRef | None, Query(description="Only erasures of this person.")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> ErasurePage:
    total, items = await service.list(subject_ref=subject_ref, limit=limit, offset=offset)
    return ErasurePage(total=total, items=[describe(item) for item in items])


@router.get("/{erasure_id}", summary="Show one erasure and its certificate")
async def get_erasure(erasure_id: uuid.UUID, service: ErasureDep, _: AnyCaller) -> ErasureResponse:
    return describe(await service.get(erasure_id))

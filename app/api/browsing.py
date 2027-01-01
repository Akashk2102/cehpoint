import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import BrowsingDep
from app.api.security import require_admin
from app.schemas.browsing import (
    AuditPage,
    AuditTrigger,
    EventStatus,
    SubjectMemories,
    SubjectPage,
)
from app.schemas.memory import Name

router = APIRouter(prefix="/api/v1", tags=["browsing"], dependencies=[Depends(require_admin)])

Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]


@router.get("/subjects", summary="List people, with how much is stored about each")
async def list_subjects(
    service: BrowsingDep,
    search: Annotated[
        Name | None, Query(description="Part of the subject_ref or display name.")
    ] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> SubjectPage:
    return await service.subjects(search=search, limit=limit, offset=offset)


@router.get("/subjects/{subject_id}/memories", summary="Show everything stored about one person")
async def subject_memories(
    subject_id: uuid.UUID,
    service: BrowsingDep,
    status: EventStatus = EventStatus.ALL,
    limit: Limit = 100,
    offset: Offset = 0,
) -> SubjectMemories:
    """`status`, `limit` and `offset` apply to the events. All summaries are always returned."""
    return await service.memories(subject_id, status=status, limit=limit, offset=offset)


@router.get("/audit-logs", summary="Show the audit trail, newest first")
async def list_audit_logs(
    service: BrowsingDep,
    trigger_type: AuditTrigger | None = None,
    action: Annotated[Name | None, Query(description="For example event.created.")] = None,
    subject_id: uuid.UUID | None = None,
    before_id: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
    limit: Limit = 50,
) -> AuditPage:
    return await service.audit(
        trigger_type=trigger_type,
        action=action,
        subject_id=subject_id,
        before_id=before_id,
        limit=limit,
    )

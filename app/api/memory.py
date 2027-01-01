from typing import Annotated

from fastapi import APIRouter, Body, status

from app.api.dependencies import RecallDep, WriterDep
from app.api.security import AnyCaller, RecallingCaller, WritingCaller
from app.schemas.examples import RECALL_EXAMPLES, SAVE_EXAMPLES
from app.schemas.memory import (
    EventCreate,
    EventCreated,
    RecallRequest,
    RecallResponse,
    ScoreWeights,
)

router = APIRouter(prefix="/api/v1", tags=["memory"])


@router.post("/events", status_code=status.HTTP_201_CREATED, summary="Remember something")
async def create_event(
    body: Annotated[EventCreate, Body(openapi_examples=SAVE_EXAMPLES)],
    writer: WriterDep,
    caller: WritingCaller,
) -> EventCreated:
    [saved] = await writer.write([body], actor=caller.actor)
    event = saved.event
    return EventCreated(
        event_id=event.id,
        subject_id=event.subject_id,
        category=event.category,
        occurred_at=event.occurred_at,
        expires_at=event.expires_at,
        superseded_event_ids=saved.superseded_event_ids,
        superseded_by_event_id=event.superseded_by_id,
    )


@router.post("/recall", summary="Find the most relevant memories, with a score breakdown")
async def recall(
    body: Annotated[RecallRequest, Body(openapi_examples=RECALL_EXAMPLES)],
    service: RecallDep,
    caller: RecallingCaller,
) -> RecallResponse:
    return await service.recall(body, actor=caller.actor)


@router.get("/recall/default-weights", summary="Show the score weights used by default")
async def default_weights(service: RecallDep, _: AnyCaller) -> ScoreWeights:
    return service.default_weights

"""Every request the SDK can make, described once and sent by both clients."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Generic, TypeVar
from urllib.parse import quote
from uuid import UUID

import httpx
from pydantic import TypeAdapter, ValidationError

from agent_memory.errors import ERRORS_BY_STATUS, MemoryApiError, RateLimitError
from agent_memory.models import (
    Erasure,
    ErasurePage,
    Health,
    Policy,
    RecallResult,
    SavedEvent,
    ScoreWeights,
)

T = TypeVar("T")


@dataclass(frozen=True)
class Call(Generic[T]):
    method: str
    path: str
    returns: Any
    body: dict[str, Any] | None = None
    params: dict[str, Any] | None = None
    # Error statuses that still carry a normal answer.
    also_ok: tuple[int, ...] = ()

    def request(self) -> dict[str, Any]:
        request: dict[str, Any] = {"method": self.method, "url": self.path}
        if self.body is not None:
            request["json"] = self.body
        if self.params is not None:
            request["params"] = self.params
        return request

    def read(self, response: httpx.Response) -> T:
        if not response.is_success and response.status_code not in self.also_ok:
            if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
                wait = response.headers.get("Retry-After", "")
                raise RateLimitError(
                    _detail(response),
                    response.status_code,
                    retry_after=int(wait) if wait.isdecimal() else None,
                )
            error = ERRORS_BY_STATUS.get(response.status_code, MemoryApiError)
            raise error(_detail(response), response.status_code)
        try:
            return TypeAdapter(self.returns).validate_json(response.content)
        except ValidationError as error:
            raise MemoryApiError(
                "The answer was not in the expected format. Check the service address.",
                response.status_code,
            ) from error


def _detail(response: httpx.Response) -> Any:
    try:
        return response.json()["detail"]
    except (ValueError, KeyError, TypeError):
        return response.reason_phrase


def _given(**values: Any) -> dict[str, Any]:
    """Leave out what the caller did not set, so the service applies its own defaults."""
    return {name: value for name, value in values.items() if value is not None}


def health() -> Call[Health]:
    return Call("GET", "/health", Health, also_ok=(503,))


def remember(
    subject_ref: str,
    content: str,
    *,
    category: str,
    subject_name: str | None,
    fact_key: str | None,
    importance: float | None,
    session_id: str | None,
    source: str | None,
    metadata: dict[str, Any] | None,
    occurred_at: datetime | None,
) -> Call[SavedEvent]:
    body = _given(
        subject_ref=subject_ref,
        content=content,
        category=category,
        subject_name=subject_name,
        fact_key=fact_key,
        importance=importance,
        session_id=session_id,
        source=source,
        metadata=metadata,
        occurred_at=occurred_at.isoformat() if occurred_at else None,
    )
    return Call("POST", "/api/v1/events", SavedEvent, body)


def recall(
    subject_ref: str,
    query: str,
    *,
    limit: int | None,
    categories: Sequence[str] | None,
    include_superseded: bool | None,
    weights: ScoreWeights | None,
) -> Call[RecallResult]:
    body = _given(
        subject_ref=subject_ref,
        query=query,
        limit=limit,
        categories=list(categories) if categories is not None else None,
        include_superseded=include_superseded,
        weights=weights.model_dump() if weights else None,
    )
    return Call("POST", "/api/v1/recall", RecallResult, body)


def default_weights() -> Call[ScoreWeights]:
    return Call("GET", "/api/v1/recall/default-weights", ScoreWeights)


def list_policies() -> Call[list[Policy]]:
    return Call("GET", "/api/v1/policies", list[Policy])


def _policy_path(category: str) -> str:
    return f"/api/v1/policies/{quote(category, safe='')}"


def get_policy(category: str) -> Call[Policy]:
    return Call("GET", _policy_path(category), Policy)


def update_policy(category: str, **changes: Any) -> Call[Policy]:
    return Call("PATCH", _policy_path(category), Policy, _given(**changes))


def erase_subject(subject_ref: str, *, requested_by: str, reason: str | None) -> Call[Erasure]:
    body = _given(subject_ref=subject_ref, requested_by=requested_by, reason=reason)
    return Call("POST", "/api/v1/erasure", Erasure, body)


def list_erasures(
    *, subject_ref: str | None, limit: int | None, offset: int | None
) -> Call[ErasurePage]:
    params = _given(subject_ref=subject_ref, limit=limit, offset=offset)
    return Call("GET", "/api/v1/erasure", ErasurePage, params=params)


def get_erasure(erasure_id: UUID | str) -> Call[Erasure]:
    return Call("GET", f"/api/v1/erasure/{quote(str(erasure_id), safe='')}", Erasure)

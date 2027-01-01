"""The normal and the asyncio client. They have the same methods."""

import os
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Self, TypeVar
from uuid import UUID

import httpx

from agent_memory import _calls
from agent_memory.errors import ServiceUnavailableError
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

DEFAULT_URL = "http://127.0.0.1:8000"
DEFAULT_TIMEOUT = 30.0
API_KEY_VARIABLE = "MEMORY_API_KEY"


def _headers(api_key: str | None) -> dict[str, str]:
    key = api_key or os.environ.get(API_KEY_VARIABLE)
    return {"X-API-Key": key} if key else {}


def _no_answer(error: httpx.TransportError) -> ServiceUnavailableError:
    return ServiceUnavailableError(f"The memory service did not answer ({type(error).__name__})")


class MemoryClient:
    """Use it with `with`, or call `close()` when done.

    Without `api_key`, the key is read from the environment variable `MEMORY_API_KEY`.
    `transport` replaces the network connection, for example with `httpx.MockTransport` in tests.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_URL,
        *,
        api_key: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._http = httpx.Client(
            base_url=base_url, headers=_headers(api_key), timeout=timeout, transport=transport
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _send(self, call: _calls.Call[T]) -> T:
        try:
            response = self._http.request(**call.request())
        except httpx.TransportError as error:
            raise _no_answer(error) from error
        return call.read(response)

    def health(self) -> Health:
        """State of the service and its database."""
        return self._send(_calls.health())

    def remember(
        self,
        subject_ref: str,
        content: str,
        *,
        category: str,
        subject_name: str | None = None,
        fact_key: str | None = None,
        importance: float | None = None,
        session_id: str | None = None,
        source: str | None = None,
        metadata: dict[str, Any] | None = None,
        occurred_at: datetime | None = None,
    ) -> SavedEvent:
        """Save one memory. Use `fact_key` for facts that can change, such as a phone number."""
        return self._send(
            _calls.remember(
                subject_ref,
                content,
                category=category,
                subject_name=subject_name,
                fact_key=fact_key,
                importance=importance,
                session_id=session_id,
                source=source,
                metadata=metadata,
                occurred_at=occurred_at,
            )
        )

    def recall(
        self,
        subject_ref: str,
        query: str,
        *,
        limit: int | None = None,
        categories: Sequence[str] | None = None,
        include_superseded: bool | None = None,
        weights: ScoreWeights | None = None,
    ) -> RecallResult:
        """Find the most relevant memories, best first, with their score parts."""
        return self._send(
            _calls.recall(
                subject_ref,
                query,
                limit=limit,
                categories=categories,
                include_superseded=include_superseded,
                weights=weights,
            )
        )

    def default_weights(self) -> ScoreWeights:
        """The weights the service uses when a recall sends none."""
        return self._send(_calls.default_weights())

    def list_policies(self) -> list[Policy]:
        """The retention rules of every category."""
        return self._send(_calls.list_policies())

    def get_policy(self, category: str) -> Policy:
        """One category's retention rules."""
        return self._send(_calls.get_policy(category))

    def update_policy(
        self,
        category: str,
        *,
        ttl_days: int | None = None,
        half_life_days: float | None = None,
        auto_delete: bool | None = None,
        auto_consolidate: bool | None = None,
        replace_outdated: bool | None = None,
    ) -> Policy:
        """Change only the settings that are passed."""
        return self._send(
            _calls.update_policy(
                category,
                ttl_days=ttl_days,
                half_life_days=half_life_days,
                auto_delete=auto_delete,
                auto_consolidate=auto_consolidate,
                replace_outdated=replace_outdated,
            )
        )

    def erase_subject(
        self, subject_ref: str, *, requested_by: str, reason: str | None = None
    ) -> Erasure:
        """Permanently delete everything about a person. This cannot be undone."""
        return self._send(
            _calls.erase_subject(subject_ref, requested_by=requested_by, reason=reason)
        )

    def list_erasures(
        self,
        *,
        subject_ref: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> ErasurePage:
        """Past erasures, newest first. They match a given person, but cannot show who it was."""
        return self._send(_calls.list_erasures(subject_ref=subject_ref, limit=limit, offset=offset))

    def get_erasure(self, erasure_id: UUID | str) -> Erasure:
        """One erasure and its Deletion Certificate."""
        return self._send(_calls.get_erasure(erasure_id))


class AsyncMemoryClient:
    """Use it with `async with`, or call `aclose()` when done.

    Without `api_key`, the key is read from the environment variable `MEMORY_API_KEY`.
    `transport` replaces the network connection, for example with `httpx.ASGITransport` in tests.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_URL,
        *,
        api_key: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url, headers=_headers(api_key), timeout=timeout, transport=transport
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _send(self, call: _calls.Call[T]) -> T:
        try:
            response = await self._http.request(**call.request())
        except httpx.TransportError as error:
            raise _no_answer(error) from error
        return call.read(response)

    async def health(self) -> Health:
        """State of the service and its database."""
        return await self._send(_calls.health())

    async def remember(
        self,
        subject_ref: str,
        content: str,
        *,
        category: str,
        subject_name: str | None = None,
        fact_key: str | None = None,
        importance: float | None = None,
        session_id: str | None = None,
        source: str | None = None,
        metadata: dict[str, Any] | None = None,
        occurred_at: datetime | None = None,
    ) -> SavedEvent:
        """Save one memory. Use `fact_key` for facts that can change, such as a phone number."""
        return await self._send(
            _calls.remember(
                subject_ref,
                content,
                category=category,
                subject_name=subject_name,
                fact_key=fact_key,
                importance=importance,
                session_id=session_id,
                source=source,
                metadata=metadata,
                occurred_at=occurred_at,
            )
        )

    async def recall(
        self,
        subject_ref: str,
        query: str,
        *,
        limit: int | None = None,
        categories: Sequence[str] | None = None,
        include_superseded: bool | None = None,
        weights: ScoreWeights | None = None,
    ) -> RecallResult:
        """Find the most relevant memories, best first, with their score parts."""
        return await self._send(
            _calls.recall(
                subject_ref,
                query,
                limit=limit,
                categories=categories,
                include_superseded=include_superseded,
                weights=weights,
            )
        )

    async def default_weights(self) -> ScoreWeights:
        """The weights the service uses when a recall sends none."""
        return await self._send(_calls.default_weights())

    async def list_policies(self) -> list[Policy]:
        """The retention rules of every category."""
        return await self._send(_calls.list_policies())

    async def get_policy(self, category: str) -> Policy:
        """One category's retention rules."""
        return await self._send(_calls.get_policy(category))

    async def update_policy(
        self,
        category: str,
        *,
        ttl_days: int | None = None,
        half_life_days: float | None = None,
        auto_delete: bool | None = None,
        auto_consolidate: bool | None = None,
        replace_outdated: bool | None = None,
    ) -> Policy:
        """Change only the settings that are passed."""
        return await self._send(
            _calls.update_policy(
                category,
                ttl_days=ttl_days,
                half_life_days=half_life_days,
                auto_delete=auto_delete,
                auto_consolidate=auto_consolidate,
                replace_outdated=replace_outdated,
            )
        )

    async def erase_subject(
        self, subject_ref: str, *, requested_by: str, reason: str | None = None
    ) -> Erasure:
        """Permanently delete everything about a person. This cannot be undone."""
        return await self._send(
            _calls.erase_subject(subject_ref, requested_by=requested_by, reason=reason)
        )

    async def list_erasures(
        self,
        *,
        subject_ref: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> ErasurePage:
        """Past erasures, newest first. They match a given person, but cannot show who it was."""
        return await self._send(
            _calls.list_erasures(subject_ref=subject_ref, limit=limit, offset=offset)
        )

    async def get_erasure(self, erasure_id: UUID | str) -> Erasure:
        """One erasure and its Deletion Certificate."""
        return await self._send(_calls.get_erasure(erasure_id))

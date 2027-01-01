"""Typed client for the Agent Memory Service."""

from agent_memory.client import AsyncMemoryClient, MemoryClient
from agent_memory.errors import (
    AuthenticationError,
    InvalidRequestError,
    MemoryApiError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServiceUnavailableError,
)
from agent_memory.models import (
    DeletionCertificate,
    Erasure,
    ErasurePage,
    Health,
    Memory,
    Policy,
    RecallResult,
    SavedEvent,
    ScoreParts,
    ScoreWeights,
)

__all__ = [
    "AsyncMemoryClient",
    "AuthenticationError",
    "DeletionCertificate",
    "Erasure",
    "ErasurePage",
    "Health",
    "InvalidRequestError",
    "Memory",
    "MemoryApiError",
    "MemoryClient",
    "NotFoundError",
    "PermissionDeniedError",
    "Policy",
    "RateLimitError",
    "RecallResult",
    "SavedEvent",
    "ScoreParts",
    "ScoreWeights",
    "ServiceUnavailableError",
]

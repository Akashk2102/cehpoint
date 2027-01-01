"""How problems are reported. No answer repeats what the caller sent."""

import logging
import re

from agent_memory import MemoryApiError, RateLimitError
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError

from app.core.errors import (
    JobAlreadyRunningError,
    MemoryServiceError,
    NotAllowedError,
    NotFoundError,
    NotSignedInError,
    RateLimitedError,
)
from app.core.logging import error_name

# The first match counts. Anything else is a problem with the input.
STATUS_CODES: list[tuple[type[MemoryServiceError], int]] = [
    (NotSignedInError, status.HTTP_401_UNAUTHORIZED),
    (NotAllowedError, status.HTTP_403_FORBIDDEN),
    (NotFoundError, status.HTTP_404_NOT_FOUND),
    (JobAlreadyRunningError, status.HTTP_409_CONFLICT),
    (RateLimitedError, status.HTTP_429_TOO_MANY_REQUESTS),
]
# What a field name of this API looks like. Any other name could itself be personal data.
FIELD_NAME = re.compile(r"[a-z_]{1,40}")
logger = logging.getLogger(__name__)


def add_to(app: FastAPI) -> None:
    app.exception_handler(MemoryServiceError)(handle_service_error)
    app.exception_handler(MemoryApiError)(handle_agent_error)
    app.exception_handler(RequestValidationError)(handle_invalid_request)
    app.exception_handler(OSError)(handle_unreachable_database)
    app.exception_handler(DBAPIError)(handle_unreachable_database)


async def handle_unreachable_database(_: Request, error: OSError | DBAPIError) -> JSONResponse:
    """A lost or refused connection. Any other database error is a bug, and stays a 500."""
    if isinstance(error, DBAPIError) and not error.connection_invalidated:
        raise error
    logger.error("The database cannot be reached: %s", error_name(error))
    return JSONResponse(
        {"detail": "The database cannot be reached. Nothing was changed. Try again shortly."},
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
    )


async def handle_service_error(_: Request, error: MemoryServiceError) -> JSONResponse:
    status_code = next(
        (code for kind, code in STATUS_CODES if isinstance(error, kind)),
        status.HTTP_422_UNPROCESSABLE_CONTENT,
    )
    headers = {}
    if isinstance(error, RateLimitedError):
        headers["Retry-After"] = str(error.retry_after)
    elif isinstance(error, NotSignedInError):
        headers["WWW-Authenticate"] = "Bearer"
    return JSONResponse({"detail": str(error)}, status_code=status_code, headers=headers)


async def handle_agent_error(_: Request, error: MemoryApiError) -> JSONResponse:
    """The sample agent's own request was refused. Pass the reason on."""
    status_code = error.status_code or status.HTTP_502_BAD_GATEWAY
    detail = error.detail
    if status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN):
        # The person chatting is signed in. It is the agent's key that does not work.
        status_code = status.HTTP_502_BAD_GATEWAY
        detail = (
            f"The sample agent could not use the memory service: {detail} "
            "The README explains how to give it a new key."
        )
    headers = {}
    if isinstance(error, RateLimitError) and error.retry_after is not None:
        headers["Retry-After"] = str(error.retry_after)
    return JSONResponse({"detail": detail}, status_code=status_code, headers=headers)


async def handle_invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
    # The default handler repeats the submitted value, which could be personal data or a password.
    problems = [
        {
            "loc": [_safe_name(part) for part in item["loc"]],
            "msg": item["msg"],
            "type": item["type"],
        }
        for item in error.errors()
    ]
    return JSONResponse({"detail": problems}, status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)


def _safe_name(part: str | int) -> str | int:
    if isinstance(part, int) or FIELD_NAME.fullmatch(part):
        return part
    return "(unknown field)"

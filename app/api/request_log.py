"""One log line per request, and the headers and size limit that apply to every request."""

import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse

from app.core.logging import request_id

# The largest valid request is well below this, even with every character escaped.
MAX_BODY_BYTES = 100_000
logger = logging.getLogger("app.requests")


async def handle_request(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    current = str(uuid.uuid4())
    token = request_id.set(current)
    started = time.perf_counter()
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    try:
        response = _too_large(request) or await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = current
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.url.path.startswith("/api/"):
            # Memories, certificates and keys must not stay in a browser's or proxy's cache.
            response.headers["Cache-Control"] = "no-store"
        return response
    finally:
        caller = getattr(request.state, "caller", None)
        logger.info(
            "request",
            extra={
                "fields": {
                    "method": request.method,
                    "path": _path_to_log(request),
                    "status": status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                    "actor": f"{caller.kind}:{caller.name}" if caller else None,
                    "key_prefix": caller.key_prefix if caller else None,
                }
            },
        )
        request_id.reset(token)


def _path_to_log(request: Request) -> str:
    """The address pattern, such as /api/v1/subjects/{subject_id}/memories. An address that does not
    exist is not written down, because somebody could have put a name or a key in it."""
    route = request.scope.get("route")
    if pattern := getattr(route, "path_format", None) or getattr(route, "path", None):
        return pattern
    return "/console/*" if request.url.path.startswith("/console/") else "(no such address)"


def _too_large(request: Request) -> Response | None:
    length = request.headers.get("content-length")
    if length is None and "transfer-encoding" in request.headers:
        return JSONResponse(
            {"detail": "Send the size of the request in Content-Length."},
            status_code=status.HTTP_411_LENGTH_REQUIRED,
        )
    if length is not None and (not length.isdecimal() or int(length) > MAX_BODY_BYTES):
        return JSONResponse(
            {"detail": f"The request is larger than {MAX_BODY_BYTES:,} bytes."},
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
        )
    return None

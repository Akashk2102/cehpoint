from typing import Any


class MemoryApiError(Exception):
    """The service refused the request or could not be reached."""

    def __init__(self, detail: Any, status_code: int | None = None) -> None:
        self.detail = detail
        # Empty when there was no answer at all.
        self.status_code = status_code
        super().__init__(f"{status_code}: {detail}" if status_code else str(detail))


class AuthenticationError(MemoryApiError):
    """The API key is missing or not valid."""


class PermissionDeniedError(MemoryApiError):
    """The API key was revoked, has expired, or may not do this."""


class NotFoundError(MemoryApiError):
    """The person, category or erasure does not exist."""


class InvalidRequestError(MemoryApiError):
    """The input was rejected. `detail` says why."""


class RateLimitError(MemoryApiError):
    """Too many requests. Nothing was done, so the request can be repeated after `retry_after`."""

    def __init__(
        self, detail: Any, status_code: int | None = None, retry_after: int | None = None
    ) -> None:
        super().__init__(detail, status_code)
        # Seconds to wait, if the service said so.
        self.retry_after = retry_after


class ServiceUnavailableError(MemoryApiError):
    """The service did not answer, or its database is down."""


ERRORS_BY_STATUS: dict[int, type[MemoryApiError]] = {
    401: AuthenticationError,
    403: PermissionDeniedError,
    404: NotFoundError,
    422: InvalidRequestError,
    503: ServiceUnavailableError,
}

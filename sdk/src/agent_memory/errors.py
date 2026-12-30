from typing import Any


class MemoryApiError(Exception):
    """The service refused the request or could not be reached."""

    def __init__(self, detail: Any, status_code: int | None = None) -> None:
        self.detail = detail
        # Empty when there was no answer at all.
        self.status_code = status_code
        super().__init__(f"{status_code}: {detail}" if status_code else str(detail))


class NotFoundError(MemoryApiError):
    """The person, category or erasure does not exist."""


class InvalidRequestError(MemoryApiError):
    """The input was rejected. `detail` says why."""


class ServiceUnavailableError(MemoryApiError):
    """The service did not answer, or its database is down."""


ERRORS_BY_STATUS: dict[int, type[MemoryApiError]] = {
    404: NotFoundError,
    422: InvalidRequestError,
    503: ServiceUnavailableError,
}

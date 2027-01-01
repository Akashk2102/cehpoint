class MemoryServiceError(Exception):
    """A problem the caller can fix. The message is safe to show to them."""


class NotFoundError(MemoryServiceError):
    """What the caller asked for does not exist."""


class UnknownCategoryError(MemoryServiceError):
    def __init__(self, known: list[str]) -> None:
        # What was sent is not repeated, because it could be anything.
        super().__init__(f"Unknown category. Use one of: {', '.join(sorted(known))}.")


class AlreadyExpiredError(MemoryServiceError):
    def __init__(self, category: str, ttl_days: int) -> None:
        super().__init__(
            f"This event is older than the {ttl_days}-day retention limit for '{category}', "
            "so it was not stored."
        )


class PolicyNotFoundError(NotFoundError):
    def __init__(self) -> None:
        super().__init__("There is no retention policy for this category.")


class JobAlreadyRunningError(MemoryServiceError):
    def __init__(self) -> None:
        super().__init__("Another job is still running. Try again when it has finished.")


class SubjectNotFoundError(NotFoundError):
    def __init__(self) -> None:
        super().__init__("This person does not exist: nothing is stored about them.")


class ErasureNotFoundError(NotFoundError):
    def __init__(self) -> None:
        super().__init__("There is no erasure with this id.")


class IdentifyingRequesterError(MemoryServiceError):
    def __init__(self) -> None:
        super().__init__(
            "requested_by contains the person's own name or id. It is kept permanently, so enter "
            "a team or role instead."
        )


class NotSignedInError(MemoryServiceError):
    """The caller did not prove who they are."""


class NotAllowedError(MemoryServiceError):
    """The caller is known, but may not do this."""


class ApiKeyNotFoundError(NotFoundError):
    def __init__(self) -> None:
        super().__init__("There is no API key with this id or prefix.")


class RateLimitedError(MemoryServiceError):
    def __init__(self, retry_after: int) -> None:
        self.retry_after = retry_after
        seconds = "1 second" if retry_after == 1 else f"{retry_after} seconds"
        super().__init__(f"Too many requests. Try again in {seconds}.")

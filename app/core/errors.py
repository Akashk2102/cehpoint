class MemoryServiceError(Exception):
    """A problem the caller can fix. The message is safe to show to them."""


class UnknownCategoryError(MemoryServiceError):
    def __init__(self, category: str, known: list[str]) -> None:
        super().__init__(f"Unknown category '{category}'. Use one of: {', '.join(sorted(known))}.")


class AlreadyExpiredError(MemoryServiceError):
    def __init__(self, category: str, ttl_days: int) -> None:
        super().__init__(
            f"This event is older than the {ttl_days}-day retention limit for '{category}', "
            "so it was not stored."
        )


class PolicyNotFoundError(MemoryServiceError):
    def __init__(self, category: str) -> None:
        super().__init__(f"There is no retention policy for '{category}'.")


class JobAlreadyRunningError(MemoryServiceError):
    def __init__(self) -> None:
        super().__init__("Another job is still running. Try again when it has finished.")


class SubjectNotFoundError(MemoryServiceError):
    def __init__(self) -> None:
        super().__init__("No subject with this subject_ref exists.")

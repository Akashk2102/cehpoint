"""Limits on how often one caller may do something.

Each caller has a bucket that holds `per_minute` requests and refills evenly. Short bursts are
therefore fine, and a caller who keeps going faster than the limit is told when to come back.

The buckets are kept in this process's memory. They start full again after a restart, and several
processes would each count on their own.
"""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass

from app.core.errors import RateLimitedError

MAX_CALLERS = 10_000


@dataclass
class Bucket:
    left: float
    updated: float


class RateLimiter:
    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._capacity = per_minute
        self._per_second = per_minute / 60
        self._clock = clock
        self._buckets: dict[str, Bucket] = {}

    def take(self, caller: str) -> None:
        """Count one request, or raise RateLimitedError if the caller has none left."""
        now = self._clock()
        if caller not in self._buckets and len(self._buckets) >= MAX_CALLERS:
            self._forget_idle(now)
        bucket = self._buckets.setdefault(caller, Bucket(self._capacity, now))
        bucket.left = self._refilled(bucket, now)
        bucket.updated = now
        if bucket.left < 1:
            raise RateLimitedError(math.ceil((1 - bucket.left) / self._per_second))
        bucket.left -= 1

    def _refilled(self, bucket: Bucket, now: float) -> float:
        return min(self._capacity, bucket.left + (now - bucket.updated) * self._per_second)

    def _forget_idle(self, now: float) -> None:
        """A full bucket is the same as none, so it can be dropped."""
        self._buckets = {
            caller: bucket
            for caller, bucket in self._buckets.items()
            if self._refilled(bucket, now) < self._capacity
        }


class RateLimits:
    """The separate allowances. Using up one does not affect the others."""

    def __init__(self, *, writes: int, recalls: int, auth: int) -> None:
        self.writes = RateLimiter(writes)
        self.recalls = RateLimiter(recalls)
        self.sign_ins = RateLimiter(auth)
        self.refused_keys = RateLimiter(auth)

"""Signing in to the Admin Console.

A session is a signed cookie, so nothing is stored on the server. It ends when it expires. Changing
SESSION_SECRET or ADMIN_PASSWORD ends every session at once.
"""

import base64
import binascii
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime

from app.core.config import Settings

COOKIE = "memory_console_session"


@dataclass(frozen=True)
class AdminSession:
    username: str
    expires_at: datetime


class AdminSessions:
    def __init__(self, settings: Settings) -> None:
        self._username = settings.admin_username
        self._password = settings.admin_password.get_secret_value()
        self.max_age = int(settings.session_hours * 3600)
        self._key = hmac.new(
            settings.session_secret.get_secret_value().encode(),
            b"console session\0" + self._password.encode(),
            hashlib.sha256,
        ).digest()

    def credentials_match(self, username: str, password: str) -> bool:
        # Both are always compared, in constant time, so the timing does not show which was wrong.
        right_name = _same(username, self._username)
        right_password = _same(password, self._password)
        return right_name and right_password

    def issue(self) -> str:
        payload = json.dumps({"user": self._username, "exp": int(time.time()) + self.max_age})
        encoded = base64.urlsafe_b64encode(payload.encode()).decode()
        return f"{encoded}.{self._sign(encoded)}"

    def read(self, cookie: str) -> AdminSession | None:
        """The session in a cookie, or nothing if it was changed, has expired or is not one."""
        encoded, _, signature = cookie.partition(".")
        if not _same(signature, self._sign(encoded)):
            return None
        try:
            payload = json.loads(base64.urlsafe_b64decode(encoded))
        except (binascii.Error, ValueError):
            return None
        if payload["exp"] <= time.time() or payload["user"] != self._username:
            return None
        return AdminSession(self._username, datetime.fromtimestamp(payload["exp"], UTC))

    def _sign(self, encoded: str) -> str:
        return hmac.new(
            self._key, encoded.encode("utf-8", "surrogatepass"), hashlib.sha256
        ).hexdigest()


def _same(given: str, expected: str) -> bool:
    # Hashing first gives both sides the same length, and accepts any characters.
    return hmac.compare_digest(
        hashlib.sha256(given.encode("utf-8", "surrogatepass")).digest(),
        hashlib.sha256(expected.encode("utf-8", "surrogatepass")).digest(),
    )

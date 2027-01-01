"""The form of an agent API key, and how it is hashed.

    amk_<10 characters>_<48 characters>      for example amk_0f3a..._91bc...
    └──── prefix ─────┘ └──── secret ────┘

The prefix finds the key in the database. Only a salted hash of the whole key is stored.
"""

import hashlib
import hmac
import re
import secrets

# Agent and administrator names appear in the audit log and in log lines.
NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$"
_KEY = re.compile(r"(amk_[0-9a-f]{10})_[0-9a-f]{48}")


def new_key() -> str:
    return f"amk_{secrets.token_hex(5)}_{secrets.token_hex(24)}"


def derived_key(secret: str, purpose: str) -> str:
    """A key that is always the same for one secret, and does not reveal it."""
    digest = hmac.new(secret.encode(), purpose.encode(), hashlib.sha256).hexdigest()
    return f"amk_{digest[:10]}_{digest[10:58]}"


def is_well_formed(key: str) -> bool:
    return _KEY.fullmatch(key) is not None


def prefix_of(key: str) -> str | None:
    match = _KEY.fullmatch(key)
    return match[1] if match else None


def new_salt() -> str:
    return secrets.token_hex(16)


def hash_key(key: str, salt: str) -> str:
    # The secret is 192 random bits, so it cannot be guessed and needs no slow password hash.
    return hmac.new(salt.encode(), key.encode(), hashlib.sha256).hexdigest()


def matches(key: str, salt: str, expected_hash: str) -> bool:
    return hmac.compare_digest(hash_key(key, salt), expected_hash)

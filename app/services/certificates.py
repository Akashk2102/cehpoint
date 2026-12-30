"""Fingerprints that identify an erased person only to someone who knows who to look for."""

import hashlib
import hmac
import json

from app.models import DeletionCertificate
from app.schemas.erasure import CertificateFacts


def fingerprint(subject_ref: str, key: str) -> str:
    """A keyed hash. Without the key, guessing client ids and hashing them reveals nothing."""
    return hmac.new(key.encode(), subject_ref.encode(), hashlib.sha256).hexdigest()


def content_hash(certificate: DeletionCertificate) -> str:
    """SHA-256 of the certificate's own facts. It never covers the erased content, because a hash
    of a short text such as a phone number could be reversed by guessing."""
    facts = CertificateFacts.model_validate(certificate).model_dump(mode="json")
    return hashlib.sha256(
        json.dumps(facts, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()

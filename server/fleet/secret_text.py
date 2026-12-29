"""Digests and encryption."""

import hashlib
import hmac

from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings


def digest(text: str) -> str:
    """The database keeps only this form of a token, so a stolen copy opens nothing."""
    return hashlib.sha256(text.encode()).hexdigest()


def network_digest(secret: bytes, address: str) -> str:
    """Recognizes the same public address again without storing it."""
    return hmac.new(bytes(secret), address.encode(), hashlib.sha256).hexdigest()


def _box() -> MultiFernet:
    return MultiFernet([Fernet(key) for key in settings.ENCRYPTION_KEYS])


def encrypt(text: str) -> str:
    return _box().encrypt(text.encode()).decode() if text else ""


def decrypt(text: str) -> str:
    return _box().decrypt(text.encode()).decode() if text else ""

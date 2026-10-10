"""Encrypting stored credentials (PRD sections 39 and 108).

A mailbox connection holds an SMTP password or an OAuth refresh token. Those
are not like other rows: one of them is a customer's entire mailbox, readable
and sendable-from, and a database backup that leaks them is a different kind
of incident from one that leaks a prospect list.

So they are encrypted at rest, with the application holding the key.

**Why a separate key and not ``SECRET_KEY``.** Rotating ``SECRET_KEY``
invalidates sessions, signed cookies and password-reset links, so in practice
nobody rotates it. A key that cannot be rotated is a key that is never
rotated. ``CREDENTIALS_ENCRYPTION_KEYS`` is a list precisely so it can be:
put the new key first, keep the old one second, and every stored value
continues to decrypt while new writes use the new key.

**Why ``MultiFernet`` rather than a bare ``Fernet``.** Rotation without
downtime is the whole point, and this is what Fernet's own API offers for it.

**Dev falls back to a key derived from ``SECRET_KEY``, loudly.** Requiring the
key to run tests would mean every developer has one in a file, which is worse
than deriving one. Production refuses to start without a real key -- see
``config.settings.prod``.

**There is deliberately no transparently-encrypting model field.** One would
read better and hide the thing that matters: which columns hold secrets.
Callers encrypt and decrypt explicitly at the boundary, so a reader of
``MailboxConnection`` can see exactly where a credential enters and leaves the
database, and so a careless ``.values()`` cannot quietly materialise one.
"""

from __future__ import annotations

import base64
import hashlib
from functools import lru_cache

import structlog
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.core.exceptions import ImproperlyConfigured

logger = structlog.get_logger(__name__)

#: Marks a value as encrypted by this module. Stored values carry it so a
#: plaintext row written before encryption existed, or by a fixture, is
#: recognisable rather than being decrypted into nonsense.
PREFIX = "enc:v1:"


def _derive_key(material: str) -> bytes:
    """A Fernet key from arbitrary text.

    Fernet wants 32 url-safe base64 bytes; a human-written secret is neither.
    SHA-256 is used for its fixed width rather than as a password hash -- the
    input here is a machine-generated secret with full entropy, not a
    password, so a KDF's work factor would buy nothing.
    """
    digest = hashlib.sha256(material.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


@lru_cache(maxsize=1)
def _cipher() -> MultiFernet:
    from django.conf import settings

    configured: list[str] = list(getattr(settings, "CREDENTIALS_ENCRYPTION_KEYS", []) or [])

    if not configured:
        secret = getattr(settings, "SECRET_KEY", "")
        if not secret:
            raise ImproperlyConfigured(
                "Set CREDENTIALS_ENCRYPTION_KEYS before storing credentials."
            )
        logger.warning(
            "credentials_key_derived_from_secret_key",
            detail=(
                "No CREDENTIALS_ENCRYPTION_KEYS set, so stored credentials are "
                "encrypted with a key derived from SECRET_KEY. Rotating "
                "SECRET_KEY will make them unreadable."
            ),
        )
        configured = [secret]

    # First key encrypts; the rest only decrypt. That ordering is what makes
    # a rotation a deploy rather than a migration.
    return MultiFernet([Fernet(_derive_key(key)) for key in configured])


def reset_cipher_cache() -> None:
    """For tests that change the configured keys."""
    _cipher.cache_clear()


def encrypt(value: str) -> str:
    """Encrypt a secret for storage. An empty value stays empty."""
    if not value:
        return ""
    token = _cipher().encrypt(value.encode("utf-8")).decode("ascii")
    return f"{PREFIX}{token}"


def decrypt(value: str) -> str:
    """Read a stored secret.

    A value without the prefix is returned unchanged: it predates encryption
    or came from a fixture, and failing on it would turn an upgrade into an
    outage. A value *with* the prefix that will not decrypt raises, because
    that means the key is wrong and silently returning rubbish would have the
    product authenticate to a mail server with gibberish and lock the account.
    """
    if not value:
        return ""
    if not value.startswith(PREFIX):
        return value

    try:
        return _cipher().decrypt(value[len(PREFIX) :].encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ImproperlyConfigured(
            "A stored credential could not be decrypted. The encryption key has "
            "changed or is missing; add the previous key to "
            "CREDENTIALS_ENCRYPTION_KEYS so existing rows stay readable."
        ) from exc


def is_encrypted(value: str) -> bool:
    return bool(value) and value.startswith(PREFIX)


__all__ = ["PREFIX", "decrypt", "encrypt", "is_encrypted", "reset_cipher_cache"]

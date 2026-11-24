"""Values the database keeps that the database alone must not give away (a provider's refresh token for a person, which
renews that person's standing for weeks): sealed with AES-GCM (cryptography) under a key made from the server's own
secret (data/web.secret, which signs the sign-ins too) by HKDF-SHA256. Each value is sealed with the place it belongs
to as associated data ("identity 12 refresh"), so a sealed value copied to another row or field does not open there.

A database restored on a server with another secret opens none of them: they read as gone (None), and the people they
were for renew them at their next sign-in. A backup of the database alone gives none of them away.
"""

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

# A sealed value's beginning: its form's version, so a later form can be told from this one.
PREFIX = "s1."
# What the key is made for: the same secret makes other keys for other uses, never this one.
INFO = b"openDMT3 sealed values 1"
# AES-GCM's nonce: 12 random bytes a value (a sealer seals far fewer than the 2**32 values that would make two meet).
NONCE = 12


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class Sealer:
    """Seals and opens values with the key made from one secret (bytes, the server's own)."""

    def __init__(self, secret):
        if not isinstance(secret, bytes) or len(secret) < 16:
            raise ValueError("a sealer's secret is 16 bytes or more")
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=INFO).derive(secret)
        self._aead = AESGCM(key)

    def seal(self, text, place):
        """`text` sealed for `place` (a short text naming the row and field it is kept in)."""
        nonce = os.urandom(NONCE)
        sealed = self._aead.encrypt(nonce, text.encode("utf-8"), place.encode("utf-8"))
        return PREFIX + _b64(nonce + sealed)

    def open(self, value, place):
        """The text sealed for `place`, or None: not a sealed value, sealed for another place, by another secret, or
        changed since."""
        if not isinstance(value, str) or not value.startswith(PREFIX):
            return None
        body = value[len(PREFIX):]
        try:
            raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
            if len(raw) <= NONCE:
                return None
            return self._aead.decrypt(raw[:NONCE], raw[NONCE:], place.encode("utf-8")).decode("utf-8")
        except (InvalidTag, ValueError, UnicodeDecodeError):
            return None

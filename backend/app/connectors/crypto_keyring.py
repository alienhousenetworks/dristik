"""Tenant credential encryption with a rotatable keyring.

Format written: ``v2:<kid>:<base64(nonce || AES-256-GCM ciphertext)>``.

- CREDENTIAL_ENCRYPTION_KEY is the active 32-byte key. Accepted encodings:
  standard or URL-safe base64 (a Fernet key qualifies) or 64 hex characters.
  Anything else is rejected; a passphrase is never silently hashed into a key.
- CREDENTIAL_ENCRYPTION_KEY_PREVIOUS lists retired keys that may still decrypt.
- Legacy rows (``aesgcm:`` and the older HMAC keystream, both keyed from
  AUTH_SECRET) still decrypt so they can be re-encrypted with the active key.
- Without CREDENTIAL_ENCRYPTION_KEY, production refuses to encrypt; other
  environments fall back to the legacy AUTH_SECRET-derived key with a warning.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import logging
import os
from typing import Dict, List, Optional, Tuple

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

logger = logging.getLogger(__name__)

_AAD_V2 = b"dristik-credential-v2"
_AAD_LEGACY = b"dristik-connector-v1"
_warned_fallback = False


class CredentialKeyError(RuntimeError):
    """Raised when credentials cannot be encrypted or decrypted safely."""


def parse_key(raw: str) -> bytes:
    value = (raw or "").strip()
    if not value:
        raise CredentialKeyError("Empty credential encryption key.")
    if len(value) == 64:
        try:
            return bytes.fromhex(value)
        except ValueError:
            pass
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            padded = value + "=" * (-len(value) % 4)
            key = decoder(padded.encode("ascii"))
        except (binascii.Error, ValueError):
            continue
        if len(key) == 32:
            return key
    raise CredentialKeyError(
        "CREDENTIAL_ENCRYPTION_KEY must encode exactly 32 bytes (base64, a Fernet key, or 64 hex characters)."
    )


def _kid(key: bytes) -> str:
    return hashlib.sha256(b"dristik-kid:" + key).hexdigest()[:10]


def _legacy_key() -> bytes:
    return hashlib.sha256((settings.AUTH_SECRET or "").encode("utf-8")).digest()


def _active_key() -> Optional[bytes]:
    raw = getattr(settings, "CREDENTIAL_ENCRYPTION_KEY", None) or os.getenv("CREDENTIAL_ENCRYPTION_KEY")
    return parse_key(raw) if raw else None


def _keyring() -> Dict[str, bytes]:
    ring: Dict[str, bytes] = {}
    active = _active_key()
    if active:
        ring[_kid(active)] = active
    previous = getattr(settings, "CREDENTIAL_ENCRYPTION_KEY_PREVIOUS", None) or os.getenv("CREDENTIAL_ENCRYPTION_KEY_PREVIOUS") or ""
    for item in [p for p in previous.split(",") if p.strip()]:
        key = parse_key(item)
        ring.setdefault(_kid(key), key)
    return ring


def configured() -> bool:
    try:
        return _active_key() is not None
    except CredentialKeyError:
        return False


def active_kid() -> Optional[str]:
    key = _active_key()
    return _kid(key) if key else None


def encrypt(plaintext: str) -> str:
    key = _active_key()
    if key is None:
        if str(getattr(settings, "ENVIRONMENT", "")).lower() == "production":
            raise CredentialKeyError("Set CREDENTIAL_ENCRYPTION_KEY before storing customer credentials.")
        global _warned_fallback
        if not _warned_fallback:
            logger.warning("CREDENTIAL_ENCRYPTION_KEY is not set; using the legacy AUTH_SECRET-derived key (development only).")
            _warned_fallback = True
        nonce = os.urandom(12)
        ct = AESGCM(_legacy_key()).encrypt(nonce, plaintext.encode("utf-8"), _AAD_LEGACY)
        return "aesgcm:" + base64.b64encode(nonce + ct).decode("ascii")
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), _AAD_V2)
    return f"v2:{_kid(key)}:" + base64.b64encode(nonce + ct).decode("ascii")


def _keystream(key: bytes, nonce: bytes, size: int) -> bytes:
    output = bytearray()
    counter = 0
    while len(output) < size:
        output.extend(hmac.new(key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest())
        counter += 1
    return bytes(output[:size])


def decrypt(payload: str) -> str:
    if payload.startswith("v2:"):
        try:
            _, kid, blob_b64 = payload.split(":", 2)
        except ValueError as exc:
            raise CredentialKeyError("Malformed credential ciphertext.") from exc
        key = _keyring().get(kid)
        if key is None:
            raise CredentialKeyError(f"No configured key matches credential key id {kid}.")
        blob = base64.b64decode(blob_b64.encode("ascii"))
        return AESGCM(key).decrypt(blob[:12], blob[12:], _AAD_V2).decode("utf-8")
    if payload.startswith("aesgcm:"):
        blob = base64.b64decode(payload[len("aesgcm:"):].encode("ascii"))
        return AESGCM(_legacy_key()).decrypt(blob[:12], blob[12:], _AAD_LEGACY).decode("utf-8")
    # Oldest format: unauthenticated HMAC keystream. Readable only so it can be re-encrypted.
    blob = base64.b64decode(payload.encode("ascii"))
    nonce, cipher = blob[:16], blob[16:]
    raw = bytes(a ^ b for a, b in zip(cipher, _keystream(_legacy_key(), nonce, len(cipher))))
    return raw.decode("utf-8")


def needs_reencrypt(payload: str) -> bool:
    """True when a row is not under the active key (legacy format or a retired key)."""
    try:
        kid = active_kid()
    except CredentialKeyError:
        return False
    if kid is None:
        return False
    return not payload.startswith(f"v2:{kid}:")


def status() -> Dict[str, object]:
    """Non-secret keyring status for admin health views."""
    try:
        ring = _keyring()
        kid = active_kid()
        return {"configured": kid is not None, "active_kid": kid, "keys_loaded": len(ring), "error": None}
    except CredentialKeyError as exc:
        return {"configured": False, "active_kid": None, "keys_loaded": 0, "error": str(exc)}

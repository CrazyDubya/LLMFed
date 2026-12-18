"""Authenticated symmetric encryption, masking, and redaction for BYOK secrets.

Player-supplied AI provider API keys are encrypted at rest using Fernet
(AES-128-CBC with PKCS7 padding and HMAC-SHA256 authentication) keyed from
``LLMFED_BYOK_MASTER_KEY`` (falling back to ``LLMFED_SECRET_KEY`` or
``JWT_SECRET_KEY`` in development). Raw secrets are never returned by API
endpoints and are stripped from logs, error messages, and traces via
:func:`redact_secrets`.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import re
from typing import Iterable, Optional

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)

_DEV_FALLBACK_WARNED = False

# Patterns that look like provider API keys or bearer tokens in error strings.
_SECRET_PATTERNS = (
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"sk-proj-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{16,}"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{12,}"),
    re.compile(r"(?i)([?&](?:api_)?key=)[^&\s]+"),
)


def _derive_fernet_key() -> bytes:
    """Derive a valid 32-byte urlsafe-base64 Fernet key from server config."""
    global _DEV_FALLBACK_WARNED
    raw = (
        os.getenv("LLMFED_BYOK_MASTER_KEY")
        or os.getenv("LLMFED_SECRET_KEY")
        or os.getenv("JWT_SECRET_KEY")
    )
    if not raw:
        if not _DEV_FALLBACK_WARNED:
            _DEV_FALLBACK_WARNED = True
            logger.warning(
                "LLMFED_BYOK_MASTER_KEY is not set; using an ephemeral-grade "
                "development key for BYOK encryption. Set LLMFED_BYOK_MASTER_KEY "
                "in production."
            )
        raw = "llmfed-dev-byok-master-key-do-not-use-in-prod"
    digest = hashlib.sha256(raw.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def _fernet() -> Fernet:
    return Fernet(_derive_fernet_key())


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a plaintext API key for database storage."""
    if not isinstance(plaintext, str) or not plaintext.strip():
        raise ValueError("API key must be a non-empty string")
    token = _fernet().encrypt(plaintext.strip().encode("utf-8"))
    return token.decode("ascii")


def decrypt_secret(ciphertext: Optional[str]) -> Optional[str]:
    """Decrypt a stored API key. Returns None if ciphertext is empty."""
    if not ciphertext:
        return None
    try:
        return _fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise ValueError("Unable to decrypt stored API key; check LLMFED_BYOK_MASTER_KEY") from exc


def mask_api_key(key: Optional[str]) -> Optional[str]:
    """Return a display-safe masked hint such as ``sk-ant-••••••8f2a``."""
    if not key:
        return None
    cleaned = key.strip()
    if len(cleaned) <= 4:
        return "••••"
    suffix = cleaned[-4:]
    for prefix in ("sk-ant-", "sk-proj-", "sk-", "AIza"):
        if cleaned.startswith(prefix) and len(cleaned) > len(prefix) + 4:
            return f"{prefix}••••••{suffix}"
    return f"••••••{suffix}"


def redact_secrets(text: Optional[str], extra_secrets: Iterable[Optional[str]] = ()) -> str:
    """Remove known secrets and key-like tokens from logs, errors, and traces."""
    if not text:
        return ""
    out = str(text)
    for secret in extra_secrets:
        if secret and len(secret) >= 6:
            out = out.replace(secret, "[REDACTED]")
    for idx, pattern in enumerate(_SECRET_PATTERNS):
        if idx >= 4:
            out = pattern.sub(r"\1[REDACTED]", out)
        else:
            out = pattern.sub("[REDACTED]", out)
    return out


def fingerprint_secret(key: Optional[str]) -> str:
    """Short non-reversible hash for cache keys (never contains the secret)."""
    if not key:
        return "none"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]

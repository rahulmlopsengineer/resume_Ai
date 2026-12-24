"""Authenticated AES-256-GCM credential encryption, key rotation, and redaction."""

from __future__ import annotations

import base64
import hashlib
import os
import re

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import settings

_CREDENTIAL_PATTERN = re.compile(r"(gsk_[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]{8,})")
_AAD = b"resumeai:ai-cred:v2"
_HKDF_SALT = b"resumeai-ai-cred-hkdf-salt-v2"
_HKDF_INFO = b"resumeai-ai-cred-aes256gcm-v2"


def _key_id(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()[:8]


def _derive_aes_key(secret: str) -> bytes:
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_HKDF_SALT,
        info=_HKDF_INFO,
    )
    return hkdf.derive(secret.encode("utf-8"))


def _primary_secret() -> str:
    secret = (settings.ai_credentials_secret or "").strip()
    if settings.app_env == "production":
        if len(secret) < 32 or secret.casefold().startswith("replace-with"):
            raise ValueError(
                "AI_CREDENTIALS_SECRET must be configured with at least 32 characters in production."
            )
        return secret
    if secret and not secret.casefold().startswith("replace-with"):
        return secret
    fallback = (settings.ingestion_api_token or "").strip()
    if fallback and not fallback.casefold().startswith("replace-with"):
        return fallback
    raise ValueError(
        "AI_CREDENTIALS_SECRET (or INGESTION_API_TOKEN in development) must be set before encrypting credentials."
    )


def _candidate_secrets() -> list[str]:
    secrets_list: list[str] = [_primary_secret()]
    prev = (settings.ai_credentials_previous_secrets or "").strip()
    if prev:
        for item in prev.split(","):
            cleaned = item.strip()
            if cleaned and cleaned not in secrets_list:
                secrets_list.append(cleaned)
    return secrets_list


def encrypt_secret(plaintext: str) -> str:
    """Encrypt an API key using AES-256-GCM with a 96-bit CSPRNG nonce."""
    if not plaintext:
        return ""
    secret = _primary_secret()
    aes_key = _derive_aes_key(secret)
    nonce = os.urandom(12)
    ciphertext = AESGCM(aes_key).encrypt(nonce, plaintext.encode("utf-8"), _AAD)
    encoded = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
    return f"v2:{_key_id(secret)}:{encoded}"


def decrypt_secret(token: str | None) -> str | None:
    """Verify AES-256-GCM authentication tag and decrypt an encrypted API key."""
    if not token:
        return None
    parts = token.split(":", 2)
    if len(parts) != 3 or parts[0] != "v2" or not parts[1] or not parts[2]:
        raise ValueError("Unsupported or malformed credential envelope.")
    key_id, payload_b64 = parts[1], parts[2]
    try:
        raw = base64.urlsafe_b64decode(payload_b64.encode("ascii"))
    except Exception as exc:
        raise ValueError("Corrupted base64 credential payload.") from exc
    if len(raw) < 12 + 16 + 1:
        raise ValueError("Corrupted credential payload length.")
    nonce, ciphertext = raw[:12], raw[12:]

    candidates = _candidate_secrets()
    ordered = sorted(candidates, key=lambda s: 0 if _key_id(s) == key_id else 1)
    for candidate in ordered:
        try:
            plaintext = AESGCM(_derive_aes_key(candidate)).decrypt(
                nonce, ciphertext, _AAD
            )
            return plaintext.decode("utf-8")
        except (InvalidTag, UnicodeDecodeError):
            continue
    raise ValueError("Credential integrity check failed (invalid key or tampered ciphertext).")


def mask_api_key(secret: str | None) -> str | None:
    """Return a non-reversible masked preview such as gsk_••••abcd."""
    if not secret:
        return None
    cleaned = secret.strip()
    if len(cleaned) <= 8:
        return "••••" + cleaned[-2:]
    prefix = cleaned[:4] if cleaned.startswith("gsk_") else ""
    return f"{prefix}••••{cleaned[-4:]}"


def sanitize_error_message(message: str) -> str:
    """Strip potential API keys or bearer tokens from external error messages."""
    return _CREDENTIAL_PATTERN.sub("[redacted]", message)[:400]

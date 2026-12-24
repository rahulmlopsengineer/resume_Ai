"""PBKDF2 password hashing and HMAC-SHA256 signed revocable session tokens."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from app.core.config import settings

_PBKDF2_ITERATIONS = 600_000
_TOKEN_PREFIX = "rsu1"


def _signing_key() -> bytes:
    secret = (settings.auth_signing_secret or "").strip()
    if settings.app_env == "production" and settings.auth_mode in {"multi_user", "hybrid"}:
        if len(secret) >= 32 and not secret.casefold().startswith("replace-with"):
            return hashlib.sha256(secret.encode("utf-8")).digest()
        fallback = (settings.ingestion_api_token or "").strip()
        if len(fallback) >= 32 and not fallback.casefold().startswith("replace-with"):
            return hashlib.sha256(b"auth:" + fallback.encode("utf-8")).digest()
        raise ValueError("AUTH_SIGNING_SECRET must be set in production.")
    effective = secret or settings.ingestion_api_token or "resumeai-dev-auth-signing-key"
    return hashlib.sha256(b"auth:" + effective.encode("utf-8")).digest()


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return (
        f"pbkdf2_sha256${_PBKDF2_ITERATIONS}$"
        f"{base64.urlsafe_b64encode(salt).decode('ascii')}$"
        f"{base64.urlsafe_b64encode(dk).decode('ascii')}"
    )


def verify_password(password: str, stored_hash: str | None) -> bool:
    if not stored_hash or not password:
        return False
    try:
        scheme, iter_str, salt_b64, dk_b64 = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(dk_b64.encode("ascii"))
    except Exception:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def create_session_token(
    *,
    user_id: UUID,
    session_id: UUID,
    role: str,
    token_version: int,
    ttl_minutes: int | None = None,
) -> tuple[str, datetime]:
    ttl = ttl_minutes or settings.session_ttl_minutes
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=ttl)
    payload = {
        "sub": str(user_id),
        "sid": str(session_id),
        "role": role,
        "ver": token_version,
        "exp": int(expires_at.timestamp()),
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    signing_input = f"{_TOKEN_PREFIX}.{payload_b64}".encode("ascii")
    sig = hmac.new(_signing_key(), signing_input, hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return f"{_TOKEN_PREFIX}.{payload_b64}.{sig_b64}", expires_at


def verify_session_token(token: str) -> dict[str, Any] | None:
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != _TOKEN_PREFIX:
        return None
    _, payload_b64, sig_b64 = parts
    signing_input = f"{_TOKEN_PREFIX}.{payload_b64}".encode("ascii")
    try:
        expected_sig = hmac.new(_signing_key(), signing_input, hashlib.sha256).digest()
        padded_sig = sig_b64 + "=" * (-len(sig_b64) % 4)
        actual_sig = base64.urlsafe_b64decode(padded_sig.encode("ascii"))
    except Exception:
        return None
    if not hmac.compare_digest(actual_sig, expected_sig):
        return None
    try:
        padded_payload = payload_b64 + "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded_payload.encode("ascii")))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    exp = payload.get("exp")
    if not isinstance(exp, int) or exp <= int(time.time()):
        return None
    return payload

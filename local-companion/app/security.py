"""Security, pairing TTL, rate-limiting, revocable tokens, and DNS-rebinding guards."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import Header, HTTPException

from app.config import config

SAFE_MODEL_TAG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,119}$")
PAIRING_CODE_TTL_SECONDS = 600
TOKEN_TTL_HOURS = 24
PAIR_MAX_ATTEMPTS_PER_MINUTE = 5


def validate_safe_model_identifier(model_id: str) -> str:
    cleaned = (model_id or "").strip()
    if (
        not cleaned
        or ".." in cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or not SAFE_MODEL_TAG_RE.match(cleaned)
    ):
        raise HTTPException(
            422,
            detail={
                "code": "INVALID_MODEL_ID",
                "message": "Model identifier contains unsupported characters.",
            },
        )
    return cleaned


def is_valid_local_host_header(host_header: str | None, port: int) -> bool:
    if not host_header:
        return False
    host_only = host_header.strip().lower()
    allowed_hosts = {
        "127.0.0.1",
        f"127.0.0.1:{port}",
        "localhost",
        f"localhost:{port}",
        "[::1]",
        f"[::1]:{port}",
    }
    return host_only in allowed_hosts


def is_valid_origin_url(origin: str) -> bool:
    parsed = urlsplit(origin.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    if parsed.username or parsed.password or parsed.path not in ("", "/"):
        return False
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        return False
    return True


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class PairingStore:
    """Thread-safe local pairing state persisted with SHA-256 hashed revocable tokens."""

    def __init__(self, state_dir: Path | None = None) -> None:
        self.state_dir = state_dir or config.state_dir
        self.file_path = self.state_dir / "pairing.json"
        self._lock = threading.RLock()
        self._pair_failures: deque[float] = deque()
        self._state: dict[str, Any] = {}
        self._load_or_init()

    def _new_code(self) -> tuple[str, str]:
        code = f"{secrets.randbelow(900000) + 100000}"
        expires_at = (
            datetime.now(timezone.utc) + timedelta(seconds=PAIRING_CODE_TTL_SECONDS)
        ).isoformat()
        return code, expires_at

    def _load_or_init(self) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        if self.file_path.exists():
            try:
                loaded = json.loads(self.file_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and loaded.get("companion_id"):
                    self._state = loaded
                    self._state.setdefault("issued_tokens", [])
                    self._state.pop("auth_token", None)
                    if not self._state.get("pairing_code") or self._is_code_expired():
                        code, exp = self._new_code()
                        self._state["pairing_code"] = code
                        self._state["pairing_code_expires_at"] = exp
                        self._save()
                    return
            except (OSError, ValueError):
                pass
        code, exp = self._new_code()
        self._state = {
            "companion_id": secrets.token_hex(8),
            "pairing_code": code,
            "pairing_code_expires_at": exp,
            "issued_tokens": [],
            "paired_origins": [],
            "active_model": None,
            "last_used_by_model": {},
            "ui_csrf": secrets.token_urlsafe(16),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self._save()

    def _save(self) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.file_path.write_text(json.dumps(self._state, indent=2), encoding="utf-8")
        if os.name != "nt":
            try:
                self.file_path.chmod(0o600)
            except OSError:
                pass

    def _is_code_expired(self) -> bool:
        raw_exp = self._state.get("pairing_code_expires_at")
        if not raw_exp:
            return True
        try:
            exp_dt = datetime.fromisoformat(str(raw_exp))
            return datetime.now(timezone.utc) >= exp_dt
        except ValueError:
            return True

    @property
    def companion_id(self) -> str:
        return str(self._state["companion_id"])

    @property
    def pairing_code(self) -> str:
        with self._lock:
            if self._is_code_expired():
                code, exp = self._new_code()
                self._state["pairing_code"] = code
                self._state["pairing_code_expires_at"] = exp
                self._save()
            return str(self._state["pairing_code"])

    @property
    def pairing_code_expires_at(self) -> str:
        _ = self.pairing_code
        return str(self._state["pairing_code_expires_at"])

    @property
    def ui_csrf(self) -> str:
        return str(self._state.get("ui_csrf", ""))

    @property
    def active_model(self) -> str | None:
        value = self._state.get("active_model")
        return str(value) if value else None

    @property
    def last_used_by_model(self) -> dict[str, str]:
        val = self._state.get("last_used_by_model")
        return dict(val) if isinstance(val, dict) else {}

    def set_active_model(self, model_id: str | None) -> None:
        with self._lock:
            self._state["active_model"] = model_id
            self._save()

    def record_model_used(self, model_id: str) -> None:
        with self._lock:
            mapping = dict(self._state.get("last_used_by_model") or {})
            mapping[model_id] = datetime.now(timezone.utc).isoformat()
            self._state["last_used_by_model"] = mapping
            self._save()

    def allowed_origins(self) -> set[str]:
        origins = set(config.default_allowed_origins)
        for item in self._state.get("paired_origins") or []:
            if isinstance(item, str) and item.strip():
                origins.add(item.strip().rstrip("/"))
        return origins

    def is_origin_allowed(self, origin: str | None) -> bool:
        if not origin:
            return True
        cleaned = origin.strip().rstrip("/")
        return cleaned in self.allowed_origins()

    def add_allowed_origin(self, origin: str) -> str:
        cleaned = origin.strip().rstrip("/")
        if not is_valid_origin_url(cleaned):
            raise ValueError("Origin must be HTTPS (or localhost/127.0.0.1 HTTP) with no path.")
        with self._lock:
            origins = list(self._state.get("paired_origins") or [])
            if cleaned not in origins:
                origins.append(cleaned)
                self._state["paired_origins"] = origins
                self._save()
        return cleaned

    def rotate_pairing_code(self) -> str:
        with self._lock:
            code, exp = self._new_code()
            self._state["pairing_code"] = code
            self._state["pairing_code_expires_at"] = exp
            self._save()
            return code

    def verify_pairing_code(self, code: str) -> bool:
        with self._lock:
            if self._is_code_expired():
                return False
            return hmac.compare_digest(code.strip(), str(self._state["pairing_code"]))

    def verify_token(self, token: str | None) -> bool:
        if not token:
            return False
        candidate_hash = _hash_token(token.strip())
        now = datetime.now(timezone.utc)
        with self._lock:
            for entry in self._state.get("issued_tokens") or []:
                if not isinstance(entry, dict) or entry.get("revoked"):
                    continue
                try:
                    exp = datetime.fromisoformat(str(entry.get("expires_at", "")))
                except ValueError:
                    continue
                if now >= exp:
                    continue
                if hmac.compare_digest(candidate_hash, str(entry.get("token_hash", ""))):
                    return True
        return False

    def revoke_token(self, token: str | None) -> bool:
        if not token:
            return False
        target_hash = _hash_token(token.strip())
        with self._lock:
            changed = False
            for entry in self._state.get("issued_tokens") or []:
                if isinstance(entry, dict) and hmac.compare_digest(
                    target_hash, str(entry.get("token_hash", ""))
                ):
                    entry["revoked"] = True
                    changed = True
            if changed:
                self._save()
            return changed

    def revoke_all_tokens(self) -> int:
        with self._lock:
            count = 0
            for entry in self._state.get("issued_tokens") or []:
                if isinstance(entry, dict) and not entry.get("revoked"):
                    entry["revoked"] = True
                    count += 1
            self._save()
            return count

    def issue_token_for_code(self, code: str, origin: str | None = None) -> dict[str, Any]:
        with self._lock:
            now_mono = time.monotonic()
            while self._pair_failures and self._pair_failures[0] <= now_mono - 60:
                self._pair_failures.popleft()
            if len(self._pair_failures) >= PAIR_MAX_ATTEMPTS_PER_MINUTE:
                raise HTTPException(
                    429,
                    detail={
                        "code": "PAIRING_RATE_LIMITED",
                        "message": "Too many failed pairing attempts. Wait 60 seconds and retry.",
                    },
                    headers={"Retry-After": "60"},
                )
            if self._is_code_expired():
                new_code, new_exp = self._new_code()
                self._state["pairing_code"] = new_code
                self._state["pairing_code_expires_at"] = new_exp
                self._save()
                raise HTTPException(
                    401,
                    detail={
                        "code": "PAIRING_CODE_EXPIRED",
                        "message": "The pairing code expired and was rotated. Check http://127.0.0.1:43110/ for the new code.",
                    },
                )
            if not hmac.compare_digest(code.strip(), str(self._state["pairing_code"])):
                self._pair_failures.append(now_mono)
                raise HTTPException(
                    401,
                    detail={
                        "code": "INVALID_PAIRING_CODE",
                        "message": "Invalid pairing code. Check the code displayed by the Local Companion.",
                    },
                )
            if origin and is_valid_origin_url(origin):
                self.add_allowed_origin(origin)
            raw_token = secrets.token_urlsafe(32)
            now_utc = datetime.now(timezone.utc)
            expires_at = (now_utc + timedelta(hours=TOKEN_TTL_HOURS)).isoformat()
            token_id = secrets.token_hex(8)
            tokens = [
                t
                for t in (self._state.get("issued_tokens") or [])
                if isinstance(t, dict) and not t.get("revoked")
            ][-19:]
            tokens.append(
                {
                    "token_id": token_id,
                    "token_hash": _hash_token(raw_token),
                    "origin": origin or "local",
                    "revoked": False,
                    "created_at": now_utc.isoformat(),
                    "expires_at": expires_at,
                }
            )
            self._state["issued_tokens"] = tokens
            # Rotate one-time pairing code immediately after successful pairing.
            new_code, new_exp = self._new_code()
            self._state["pairing_code"] = new_code
            self._state["pairing_code_expires_at"] = new_exp
            self._pair_failures.clear()
            self._save()
            return {
                "token": raw_token,
                "token_id": token_id,
                "expires_at": expires_at,
                "companion_id": self.companion_id,
                "paired_at": now_utc.isoformat(),
            }


def extract_bearer_or_companion_token(
    authorization: str | None = Header(default=None),
    x_companion_token: str | None = Header(default=None),
) -> str | None:
    if x_companion_token:
        return x_companion_token.strip()
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None

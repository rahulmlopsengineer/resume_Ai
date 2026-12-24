"""Local Ollama API client for the Windows Local Companion."""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path
from typing import Any

import httpx

from app.config import config

_client = httpx.Client(
    timeout=httpx.Timeout(30.0),
    trust_env=False,
    limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
)


def is_ollama_binary_installed() -> bool:
    if shutil.which("ollama"):
        return True
    if os.name == "nt":
        candidate = (
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "Programs"
            / "Ollama"
            / "ollama.exe"
        )
        return candidate.is_file()
    return False


def ollama_snapshot(base_url: str | None = None) -> dict[str, Any]:
    base = (base_url or config.ollama_base_url).rstrip("/")
    installed_bin = is_ollama_binary_installed()
    try:
        version_resp = _client.get(f"{base}/api/version", timeout=2.5)
        version_resp.raise_for_status()
        tags_resp = _client.get(f"{base}/api/tags", timeout=3.0)
        tags_resp.raise_for_status()
        running_models: list[dict[str, Any]] = []
        try:
            ps_resp = _client.get(f"{base}/api/ps", timeout=2.5)
            ps_resp.raise_for_status()
            running_models = [
                row for row in (ps_resp.json().get("models") or []) if isinstance(row, dict)
            ]
        except Exception:
            pass
        models = [
            row for row in (tags_resp.json().get("models") or []) if isinstance(row, dict)
        ]
        return {
            "ollama_installed": True,
            "status": "healthy",
            "version": version_resp.json().get("version"),
            "installed": {str(row.get("name", "")): row for row in models if row.get("name")},
            "models": models,
            "running": running_models,
            "error": None,
        }
    except Exception as exc:
        return {
            "ollama_installed": installed_bin,
            "status": "unavailable",
            "version": None,
            "installed": {},
            "models": [],
            "running": [],
            "error": type(exc).__name__,
        }


def delete_model(tag: str, base_url: str | None = None) -> None:
    base = (base_url or config.ollama_base_url).rstrip("/")
    resp = _client.request(
        "DELETE",
        f"{base}/api/delete",
        json={"name": tag},
        timeout=30.0,
    )
    resp.raise_for_status()


def show_model(tag: str, base_url: str | None = None) -> dict[str, Any]:
    base = (base_url or config.ollama_base_url).rstrip("/")
    resp = _client.post(f"{base}/api/show", json={"name": tag}, timeout=5.0)
    resp.raise_for_status()
    data = resp.json()
    return data if isinstance(data, dict) else {}


def chat_generate(
    model: str,
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.0,
    context_length: int = 2048,
    timeout_seconds: int = 180,
    base_url: str | None = None,
) -> dict[str, Any]:
    base = (base_url or config.ollama_base_url).rstrip("/")
    started = time.perf_counter()
    resp = _client.post(
        f"{base}/api/chat",
        json={
            "model": model,
            "stream": False,
            "messages": messages,
            "keep_alive": "300s",
            "options": {"temperature": temperature, "num_ctx": context_length},
        },
        timeout=timeout_seconds,
    )
    resp.raise_for_status()
    data = resp.json()
    msg = data.get("message") or {}
    return {
        "model_id": model,
        "content": msg.get("content", ""),
        "duration_ms": round((time.perf_counter() - started) * 1000),
        "prompt_tokens": data.get("prompt_eval_count"),
        "generated_tokens": data.get("eval_count"),
        "done_reason": data.get("done_reason"),
    }

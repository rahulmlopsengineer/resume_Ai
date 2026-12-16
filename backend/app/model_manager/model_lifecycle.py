"""Official Ollama API lifecycle operations."""

import json
import urllib.error
import urllib.request
from typing import Any
from app.core.config import settings


def _post(path: str, body: dict[str, Any], timeout: int = 90):
    req = urllib.request.Request(
        settings.ollama_base_url.rstrip("/") + path,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            value = json.loads(response.read(2_000_000))
    except urllib.error.URLError as exc:
        raise RuntimeError(
            "Cannot reach the configured Ollama API. Check that the Ollama service is running."
        ) from exc
    if not isinstance(value, dict):
        raise RuntimeError("Ollama returned an invalid lifecycle response.")
    return value


def load(model: str, keep_alive_seconds: int = 300, timeout: int = 90):
    result = _post(
        "/api/generate",
        {
            "model": model,
            "prompt": " ",
            "stream": False,
            "keep_alive": f"{max(1, keep_alive_seconds)}s",
            "options": {"num_predict": 1},
        },
        timeout,
    )
    return {
        "model": model,
        "loaded": True,
        "duration_ms": result.get("total_duration", 0) // 1_000_000
        if isinstance(result.get("total_duration"), int)
        else None,
    }


def unload(model: str):
    _post(
        "/api/generate",
        {
            "model": model,
            "prompt": "",
            "stream": False,
            "keep_alive": 0,
            "options": {"num_predict": 0},
        },
        30,
    )
    return {"model": model, "loaded": False}

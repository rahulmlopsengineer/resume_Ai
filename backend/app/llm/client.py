"""Reusable pooled HTTP client for the local Ollama API."""

import httpx
import json

_client = httpx.Client(
    timeout=httpx.Timeout(30),
    trust_env=False,
    limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
)


def post_json(base_url, path, payload, timeout):
    try:
        response = _client.post(
            base_url.rstrip("/") + path, json=payload, timeout=timeout
        )
        response.raise_for_status()
        data = response.json()
    except httpx.TimeoutException as exc:
        raise TimeoutError(
            "The local model request timed out. Increase its timeout or use a smaller context."
        ) from exc
    except httpx.ConnectError as exc:
        raise ConnectionError(
            "Cannot reach Ollama. Start the local service and verify OLLAMA_BASE_URL."
        ) from exc
    except httpx.HTTPStatusError as exc:
        detail = (exc.response.text or "").casefold()
        if "memory" in detail or "cuda" in detail or "alloc" in detail:
            raise RuntimeError(
                "Ollama could not allocate memory for this model. Unload other models, reduce context, free system memory, or retry with CPU preference."
            ) from exc
        raise RuntimeError(
            "Ollama rejected the request. Check the installed model and runtime configuration."
        ) from exc
    except httpx.InvalidURL as exc:
        raise RuntimeError("The configured Ollama endpoint is invalid.") from exc
    except ValueError as exc:
        raise RuntimeError("Ollama returned invalid JSON.") from exc
    if not isinstance(data, dict):
        raise RuntimeError("Ollama returned an unexpected response format.")
    return data


def stream_json(base_url, path, payload, timeout):
    try:
        with _client.stream(
            "POST", base_url.rstrip("/") + path, json=payload, timeout=timeout
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if line:
                    yield json.loads(line)
    except httpx.TimeoutException as exc:
        raise TimeoutError("The local model stream timed out.") from exc
    except httpx.ConnectError as exc:
        raise ConnectionError(
            "Cannot reach Ollama. Start the local service and verify OLLAMA_BASE_URL."
        ) from exc

"""Groq Cloud OpenAI-compatible inference provider."""

from __future__ import annotations

import json
import time
from typing import Any, Iterator

import httpx

from app.ai.providers.base import AIProvider, AIProviderError, InferenceResult, ProviderHealth
from app.ai.security import sanitize_error_message
from app.core.config import settings

GROQ_CURATED_MODELS: tuple[dict[str, Any], ...] = (
    {
        "model_id": "llama-3.3-70b-versatile",
        "name": "Llama 3.3 70B Versatile",
        "family": "Llama 3.3",
        "parameter_count": "70B",
        "category": "general_purpose",
        "context_length": 128_000,
        "context_source": "Groq documentation",
        "purpose": "High-capability cloud model on Groq for recruiter drafting and structured filter extraction.",
    },
    {
        "model_id": "llama-3.1-8b-instant",
        "name": "Llama 3.1 8B Instant",
        "family": "Llama 3.1",
        "parameter_count": "8B",
        "category": "lightweight",
        "context_length": 128_000,
        "context_source": "Groq documentation",
        "purpose": "Fast, low-latency cloud model on Groq for recruiter questions and filter drafting.",
    },
    {
        "model_id": "gemma2-9b-it",
        "name": "Gemma 2 9B IT",
        "family": "Gemma 2",
        "parameter_count": "9B",
        "category": "instruction_following",
        "context_length": 8_192,
        "context_source": "Groq documentation",
        "purpose": "Instruction-tuned Gemma 2 model hosted on Groq Cloud.",
    },
)

_client = httpx.Client(
    timeout=httpx.Timeout(30.0),
    trust_env=False,
    limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
)


class GroqProvider(AIProvider):
    provider_id = "groq"
    display_name = "Groq Cloud"
    is_cloud = True

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        selected_model: str | None = None,
        timeout_seconds: int = 30,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or settings.groq_base_url or "https://api.groq.com/openai/v1").rstrip("/")
        self.selected_model = selected_model or settings.groq_default_model
        self.timeout_seconds = max(1, min(int(timeout_seconds), 120))
        self._client = http_client or _client

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _map_http_error(self, exc: httpx.HTTPStatusError) -> AIProviderError:
        status = exc.response.status_code
        body_text = ""
        try:
            payload = exc.response.json()
            if isinstance(payload, dict):
                err = payload.get("error")
                if isinstance(err, dict):
                    body_text = str(err.get("message") or "")
                elif isinstance(err, str):
                    body_text = err
        except ValueError:
            body_text = exc.response.text or ""
        safe_detail = sanitize_error_message(body_text)
        if status in (401, 403):
            return AIProviderError(
                "GROQ_INVALID_API_KEY",
                "Groq rejected the API key. Check that the key is valid and active.",
                status_code=401,
                provider_id=self.provider_id,
                actionable_hint="Open Settings → AI Models → Groq Cloud and save a valid Groq API key.",
            )
        if status == 429:
            retry_after = exc.response.headers.get("Retry-After")
            hint = (
                f"Wait {retry_after}s and retry, or switch to Local Gemma or Demo Mode."
                if retry_after
                else "Wait briefly before retrying, or switch to Local Gemma or Demo Mode."
            )
            return AIProviderError(
                "GROQ_RATE_LIMITED",
                "Groq API rate limit exceeded.",
                status_code=429,
                provider_id=self.provider_id,
                actionable_hint=hint,
            )
        if status in (400, 404) and ("model" in safe_detail.casefold() or status == 404):
            return AIProviderError(
                "INVALID_MODEL_ID",
                f"Groq could not use the selected model ({safe_detail or 'model not found'}).",
                status_code=422,
                provider_id=self.provider_id,
                actionable_hint="Select an available Groq model in Provider Settings.",
            )
        return AIProviderError(
            "GROQ_UNAVAILABLE",
            f"Groq API returned HTTP {status}: {safe_detail or 'unexpected upstream error'}.",
            status_code=502,
            provider_id=self.provider_id,
            actionable_hint="Retry shortly or test Groq connectivity in Settings → AI Models.",
        )

    def fetch_remote_models(self) -> list[dict[str, Any]]:
        if not self.api_key:
            raise AIProviderError(
                "GROQ_NOT_CONFIGURED",
                "Groq API key is not configured.",
                status_code=409,
                provider_id=self.provider_id,
                actionable_hint="Save your Groq API key in Settings → AI Models.",
            )
        try:
            response = self._client.get(
                f"{self.base_url}/models",
                headers=self._headers(),
                timeout=min(self.timeout_seconds, 15),
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                "INFERENCE_TIMEOUT",
                "Timed out while contacting Groq API.",
                status_code=504,
                provider_id=self.provider_id,
                actionable_hint="Check internet connectivity or increase the Groq timeout.",
            ) from exc
        except httpx.ConnectError as exc:
            raise AIProviderError(
                "GROQ_UNAVAILABLE",
                "Could not connect to Groq API.",
                status_code=503,
                provider_id=self.provider_id,
                actionable_hint="Verify network connectivity and the Groq API endpoint.",
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise self._map_http_error(exc) from exc
        except ValueError as exc:
            raise AIProviderError(
                "GROQ_UNAVAILABLE",
                "Groq API returned an invalid JSON response.",
                status_code=502,
                provider_id=self.provider_id,
            ) from exc
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        models: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            model_id = str(row["id"])
            if "whisper" in model_id.casefold():
                continue
            models.append(
                {
                    "model_id": model_id,
                    "context_window": row.get("context_window"),
                    "owned_by": row.get("owned_by"),
                    "active": row.get("active", True),
                }
            )
        return models

    def health_check(self) -> ProviderHealth:
        if not self.api_key:
            return ProviderHealth(
                provider_id=self.provider_id,
                display_name=self.display_name,
                status="disconnected",
                configured=False,
                is_cloud=True,
                selected_model=self.selected_model,
                available_models=[m["model_id"] for m in GROQ_CURATED_MODELS],
                message="Groq API key is not configured.",
                error_code="GROQ_NOT_CONFIGURED",
                actionable_hint="Add your Groq API key in Settings → AI Models.",
            )
        try:
            remote_models = self.fetch_remote_models()
            model_ids = [item["model_id"] for item in remote_models]
            selected_ok = not self.selected_model or not model_ids or self.selected_model in model_ids
            return ProviderHealth(
                provider_id=self.provider_id,
                display_name=self.display_name,
                status="connected" if selected_ok else "error",
                configured=True,
                is_cloud=True,
                selected_model=self.selected_model,
                available_models=model_ids or [m["model_id"] for m in GROQ_CURATED_MODELS],
                message=(
                    f"Connected to Groq Cloud ({len(model_ids)} model(s) reported)."
                    if selected_ok
                    else f"Connected, but selected model '{self.selected_model}' was not listed by Groq."
                ),
                error_code=None if selected_ok else "INVALID_MODEL_ID",
                actionable_hint=None if selected_ok else "Choose a model listed by your Groq account.",
                extra={"remote_models": remote_models},
            )
        except AIProviderError as exc:
            return ProviderHealth(
                provider_id=self.provider_id,
                display_name=self.display_name,
                status="error",
                configured=True,
                is_cloud=True,
                selected_model=self.selected_model,
                available_models=[m["model_id"] for m in GROQ_CURATED_MODELS],
                message=exc.message,
                error_code=exc.code,
                actionable_hint=exc.actionable_hint,
            )

    def list_models(self) -> list[dict[str, Any]]:
        if self.api_key:
            try:
                remote = self.fetch_remote_models()
                if remote:
                    return remote
            except AIProviderError:
                pass
        return [dict(item) for item in GROQ_CURATED_MODELS]

    def is_model_available(self, model_id: str) -> bool:
        if not self.api_key or not model_id:
            return False
        try:
            remote = self.fetch_remote_models()
            ids = {item["model_id"] for item in remote}
            return not ids or model_id in ids
        except AIProviderError:
            return False

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        context_length: int | None = None,
        timeout_seconds: int = 30,
        response_format: dict[str, Any] | None = None,
        execution_mode: str = "auto",
    ) -> InferenceResult:
        if not self.api_key:
            raise AIProviderError(
                "GROQ_NOT_CONFIGURED",
                "Groq Cloud is active, but no API key is configured.",
                status_code=409,
                provider_id=self.provider_id,
                actionable_hint="Save a Groq API key in Settings → AI Models or switch providers.",
            )
        chosen_model = model or self.selected_model or settings.groq_default_model
        body: dict[str, Any] = {
            "model": chosen_model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        if response_format is not None:
            body["response_format"] = response_format

        started = time.perf_counter()
        try:
            response = self._client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=body,
                timeout=timeout_seconds or self.timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                "INFERENCE_TIMEOUT",
                "Groq inference timed out before completing.",
                status_code=504,
                provider_id=self.provider_id,
                actionable_hint="Retry with a shorter prompt or increase timeout.",
            ) from exc
        except httpx.ConnectError as exc:
            raise AIProviderError(
                "GROQ_UNAVAILABLE",
                "Cannot connect to Groq Cloud API.",
                status_code=503,
                provider_id=self.provider_id,
                actionable_hint="Check network access or switch to Local Gemma / Demo Mode.",
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise self._map_http_error(exc) from exc
        except ValueError as exc:
            raise AIProviderError(
                "GROQ_UNAVAILABLE",
                "Groq returned invalid JSON.",
                status_code=502,
                provider_id=self.provider_id,
            ) from exc

        choices = payload.get("choices") if isinstance(payload, dict) else None
        if not isinstance(choices, list) or not choices:
            raise AIProviderError(
                "GROQ_UNAVAILABLE",
                "Groq returned no completion choices.",
                status_code=502,
                provider_id=self.provider_id,
            )
        choice = choices[0]
        content = (choice.get("message") or {}).get("content")
        if not isinstance(content, str):
            raise AIProviderError(
                "GROQ_UNAVAILABLE",
                "Groq returned an empty message payload.",
                status_code=502,
                provider_id=self.provider_id,
            )
        usage = payload.get("usage") or {}
        return InferenceResult(
            provider_id=self.provider_id,
            provider_label=self.display_name,
            model_id=str(payload.get("model") or chosen_model),
            content=content,
            is_cloud=True,
            duration_ms=round((time.perf_counter() - started) * 1000),
            prompt_tokens=usage.get("prompt_tokens"),
            generated_tokens=usage.get("completion_tokens"),
            done_reason=choice.get("finish_reason"),
        )

    def stream_generate(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        context_length: int | None = None,
        timeout_seconds: int = 60,
        execution_mode: str = "auto",
    ) -> Iterator[dict[str, Any]]:
        if not self.api_key:
            raise AIProviderError(
                "GROQ_NOT_CONFIGURED",
                "Groq Cloud is active, but no API key is configured.",
                status_code=409,
                provider_id=self.provider_id,
                actionable_hint="Save a Groq API key in Settings → AI Models.",
            )
        chosen_model = model or self.selected_model or settings.groq_default_model
        body: dict[str, Any] = {
            "model": chosen_model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        try:
            with self._client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=body,
                timeout=timeout_seconds or self.timeout_seconds,
            ) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        yield {"type": "done", "model_id": chosen_model}
                        return
                    chunk = json.loads(data_str)
                    choices = chunk.get("choices") or []
                    if choices:
                        delta = choices[0].get("delta") or {}
                        text = delta.get("content")
                        if isinstance(text, str) and text:
                            yield {"type": "token", "text": text}
                        if choices[0].get("finish_reason"):
                            usage = chunk.get("usage") or {}
                            yield {
                                "type": "done",
                                "model_id": chosen_model,
                                "done_reason": choices[0].get("finish_reason"),
                                "prompt_tokens": usage.get("prompt_tokens"),
                                "generated_tokens": usage.get("completion_tokens"),
                            }
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                "INFERENCE_TIMEOUT",
                "Groq stream timed out.",
                status_code=504,
                provider_id=self.provider_id,
            ) from exc
        except httpx.ConnectError as exc:
            raise AIProviderError(
                "NETWORK_INTERRUPTION",
                "Connection to Groq was interrupted.",
                status_code=503,
                provider_id=self.provider_id,
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise self._map_http_error(exc) from exc

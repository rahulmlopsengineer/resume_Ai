"""Local Ollama inference provider wrapping existing ResumeAI runtime services."""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path
from typing import Any, Iterator

from app.ai.providers.base import AIProvider, AIProviderError, InferenceResult, ProviderHealth
from app.core.config import settings
from app.llm.client import post_json, stream_json
from app.model_manager.resource_manager import ResourceBusy, scheduler
from app.services.model_management import ollama_snapshot


def _ollama_binary_installed() -> bool:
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


class OllamaProvider(AIProvider):
    provider_id = "ollama"
    display_name = "Local Ollama"
    is_cloud = False

    def __init__(
        self,
        *,
        base_url: str | None = None,
        selected_model: str | None = None,
        deployment_mode: str | None = None,
    ) -> None:
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.selected_model = selected_model
        self.deployment_mode = deployment_mode or settings.deployment_mode

    def _is_cloud_deployment(self) -> bool:
        return self.deployment_mode == "cloud" or settings.app_env == "production" and (
            "127.0.0.1" in self.base_url or "localhost" in self.base_url
        )

    def health_check(self) -> ProviderHealth:
        if self._is_cloud_deployment():
            return ProviderHealth(
                provider_id=self.provider_id,
                display_name=self.display_name,
                status="companion_required",
                configured=bool(self.selected_model),
                is_cloud=False,
                selected_model=self.selected_model,
                available_models=[],
                message=(
                    "Cloud backend does not access your computer's localhost. "
                    "Use the ResumeAI Local Companion in your browser to connect local Ollama."
                ),
                error_code="LOCAL_COMPANION_REQUIRED",
                actionable_hint="Start the ResumeAI Local Companion on Windows and pair it in Settings → AI Models.",
                extra={"companion_mode": True, "ollama_installed": None},
            )
        installed_bin = _ollama_binary_installed()
        snapshot = ollama_snapshot()
        installed_models = list(snapshot.get("installed", {}).keys())
        if snapshot["status"] != "healthy":
            code = "OLLAMA_NOT_RUNNING" if installed_bin else "OLLAMA_NOT_INSTALLED"
            msg = (
                "Ollama is installed, but its local service is not responding."
                if installed_bin
                else "Ollama executable was not detected on this host."
            )
            hint = (
                "Start Ollama (or launch the ResumeAI Local Companion) and refresh."
                if installed_bin
                else "Install Ollama from https://ollama.com/download and start it locally."
            )
            return ProviderHealth(
                provider_id=self.provider_id,
                display_name=self.display_name,
                status="disconnected",
                configured=bool(self.selected_model),
                is_cloud=False,
                selected_model=self.selected_model,
                available_models=[],
                message=msg,
                error_code=code,
                actionable_hint=hint,
                extra={"companion_mode": False, "ollama_installed": installed_bin},
            )
        model_ready = not self.selected_model or self.selected_model in installed_models
        return ProviderHealth(
            provider_id=self.provider_id,
            display_name=self.display_name,
            status="connected" if model_ready else "error",
            configured=bool(self.selected_model),
            is_cloud=False,
            selected_model=self.selected_model,
            available_models=installed_models,
            message=(
                f"Ollama {snapshot.get('version') or ''} ready with {len(installed_models)} installed model(s)."
                if model_ready
                else f"Ollama is running, but '{self.selected_model}' is not installed locally."
            ),
            error_code=None if model_ready else "MODEL_NOT_INSTALLED",
            actionable_hint=None if model_ready else f"Download '{self.selected_model}' in Model Library first.",
            extra={
                "companion_mode": False,
                "ollama_installed": True,
                "version": snapshot.get("version"),
                "running": snapshot.get("running"),
            },
        )

    def list_models(self) -> list[dict[str, Any]]:
        if self._is_cloud_deployment():
            return []
        snapshot = ollama_snapshot()
        return list(snapshot.get("installed", {}).values())

    def is_model_available(self, model_id: str) -> bool:
        if not model_id or self._is_cloud_deployment():
            return False
        snapshot = ollama_snapshot()
        return snapshot["status"] == "healthy" and model_id in snapshot.get("installed", {})

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        context_length: int | None = 2048,
        timeout_seconds: int = 180,
        response_format: dict[str, Any] | None = None,
        execution_mode: str = "auto",
    ) -> InferenceResult:
        if self._is_cloud_deployment():
            raise AIProviderError(
                "LOCAL_COMPANION_UNAVAILABLE",
                "Local Gemma inference must run through the ResumeAI Local Companion on your computer when using the cloud backend.",
                status_code=503,
                provider_id=self.provider_id,
                actionable_hint="Pair and start the Windows Local Companion, or switch to Groq Cloud or Demo Mode.",
            )
        chosen_model = model or self.selected_model
        if not chosen_model:
            raise AIProviderError(
                "MODEL_NOT_INSTALLED",
                "No local Ollama model is selected.",
                status_code=409,
                provider_id=self.provider_id,
                actionable_hint="Select and activate an installed local model in Settings → AI Models.",
            )
        snapshot = ollama_snapshot()
        if snapshot["status"] != "healthy":
            code = "OLLAMA_NOT_RUNNING" if _ollama_binary_installed() else "OLLAMA_NOT_INSTALLED"
            raise AIProviderError(
                code,
                "Local Ollama runtime is not reachable.",
                status_code=503,
                provider_id=self.provider_id,
                actionable_hint="Start Ollama locally (or start the Local Companion) and retry.",
            )
        if chosen_model not in snapshot.get("installed", {}):
            raise AIProviderError(
                "MODEL_NOT_INSTALLED",
                f"Model '{chosen_model}' is not installed in local Ollama.",
                status_code=409,
                provider_id=self.provider_id,
                actionable_hint="Download the model in Settings → AI Models before activating it.",
            )
        options: dict[str, Any] = {
            "temperature": temperature,
            "num_ctx": context_length or 2048,
        }
        if max_tokens is not None:
            options["num_predict"] = max_tokens
        if execution_mode == "cpu":
            options["num_gpu"] = 0
        payload: dict[str, Any] = {
            "model": chosen_model,
            "stream": False,
            "messages": messages,
            "keep_alive": "300s",
            "options": options,
        }
        if response_format is not None and isinstance(response_format, dict):
            json_schema = response_format.get("json_schema", {}).get("schema")
            if json_schema:
                payload["format"] = json_schema
        started = time.perf_counter()
        try:
            with scheduler.request(chosen_model, 1):
                result = post_json(self.base_url, "/api/chat", payload, timeout_seconds)
        except ResourceBusy as exc:
            raise AIProviderError(
                "OLLAMA_BUSY",
                str(exc),
                status_code=429,
                provider_id=self.provider_id,
            ) from exc
        except TimeoutError as exc:
            raise AIProviderError(
                "INFERENCE_TIMEOUT",
                str(exc),
                status_code=504,
                provider_id=self.provider_id,
            ) from exc
        except ConnectionError as exc:
            raise AIProviderError(
                "OLLAMA_NOT_RUNNING",
                str(exc),
                status_code=503,
                provider_id=self.provider_id,
            ) from exc
        except RuntimeError as exc:
            raise AIProviderError(
                "OLLAMA_ERROR",
                str(exc),
                status_code=502,
                provider_id=self.provider_id,
            ) from exc
        message = result.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise AIProviderError(
                "OLLAMA_ERROR",
                "Local Ollama returned no text response.",
                status_code=502,
                provider_id=self.provider_id,
            )
        return InferenceResult(
            provider_id=self.provider_id,
            provider_label=self.display_name,
            model_id=chosen_model,
            content=message["content"],
            is_cloud=False,
            duration_ms=round((time.perf_counter() - started) * 1000),
            prompt_tokens=result.get("prompt_eval_count"),
            generated_tokens=result.get("eval_count"),
            done_reason=result.get("done_reason"),
        )

    def stream_generate(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        context_length: int | None = 2048,
        timeout_seconds: int = 180,
        execution_mode: str = "auto",
    ) -> Iterator[dict[str, Any]]:
        if self._is_cloud_deployment():
            raise AIProviderError(
                "LOCAL_COMPANION_UNAVAILABLE",
                "Use the Windows Local Companion to stream local Ollama responses.",
                status_code=503,
                provider_id=self.provider_id,
            )
        chosen_model = model or self.selected_model
        if not chosen_model:
            raise AIProviderError(
                "MODEL_NOT_INSTALLED",
                "No local Ollama model is selected.",
                status_code=409,
                provider_id=self.provider_id,
            )
        options: dict[str, Any] = {
            "temperature": temperature,
            "num_ctx": context_length or 2048,
        }
        if max_tokens is not None:
            options["num_predict"] = max_tokens
        if execution_mode == "cpu":
            options["num_gpu"] = 0
        payload = {
            "model": chosen_model,
            "stream": True,
            "messages": messages,
            "keep_alive": "300s",
            "options": options,
        }
        try:
            with scheduler.request(chosen_model, 1):
                for row in stream_json(self.base_url, "/api/chat", payload, timeout_seconds):
                    message = row.get("message")
                    if (
                        isinstance(message, dict)
                        and isinstance(message.get("content"), str)
                        and message["content"]
                    ):
                        yield {"type": "token", "text": message["content"]}
                    if row.get("done"):
                        yield {
                            "type": "done",
                            "model_id": chosen_model,
                            "done_reason": row.get("done_reason"),
                            "prompt_tokens": row.get("prompt_eval_count"),
                            "generated_tokens": row.get("eval_count"),
                        }
        except ResourceBusy as exc:
            raise AIProviderError("OLLAMA_BUSY", str(exc), status_code=429, provider_id=self.provider_id) from exc
        except TimeoutError as exc:
            raise AIProviderError("INFERENCE_TIMEOUT", str(exc), status_code=504, provider_id=self.provider_id) from exc
        except ConnectionError as exc:
            raise AIProviderError("OLLAMA_NOT_RUNNING", str(exc), status_code=503, provider_id=self.provider_id) from exc

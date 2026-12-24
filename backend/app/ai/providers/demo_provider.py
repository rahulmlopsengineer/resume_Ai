"""Deterministic Demo Mode provider requiring no cloud or local LLM."""

from __future__ import annotations

import time
from typing import Any, Iterator

from app.ai.providers.base import AIProvider, InferenceResult, ProviderHealth

DEMO_MODEL_ID = "resumeai:deterministic-demo"


class DemoProvider(AIProvider):
    provider_id = "demo"
    display_name = "Demo Mode"
    is_cloud = False

    def health_check(self) -> ProviderHealth:
        return ProviderHealth(
            provider_id=self.provider_id,
            display_name=self.display_name,
            status="available",
            configured=True,
            is_cloud=False,
            selected_model=DEMO_MODEL_ID,
            available_models=[DEMO_MODEL_ID],
            message="Deterministic mode active. No external AI API or local Ollama weights required.",
        )

    def list_models(self) -> list[dict[str, Any]]:
        return [
            {
                "model_id": DEMO_MODEL_ID,
                "name": "Deterministic Recruiter Demo",
                "family": "Deterministic",
                "category": "general_purpose",
            }
        ]

    def is_model_available(self, model_id: str) -> bool:
        return model_id in ("", DEMO_MODEL_ID)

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
        started = time.perf_counter()
        last_user = next(
            (m.get("content", "").strip() for m in reversed(messages) if m.get("role") == "user"),
            "",
        )
        content = (
            "Demo Mode is active (no external LLM is running). "
            "I can deterministically draft jobs for confirmation, list your jobs, check candidate counts, "
            "interpret taxonomy-backed search filters, and run the TF-IDF evidence matcher. "
            f"Your request ({last_user[:120]}) did not match a structured workspace command; "
            "try 'Create a job for a Senior Python Engineer with Python and SQL' or connect Groq Cloud / Local Gemma in Settings → AI Models."
        )
        return InferenceResult(
            provider_id=self.provider_id,
            provider_label=self.display_name,
            model_id=DEMO_MODEL_ID,
            content=content,
            is_cloud=False,
            duration_ms=round((time.perf_counter() - started) * 1000),
            done_reason="deterministic",
            metadata={"deterministic": True},
        )

    def stream_generate(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        context_length: int | None = None,
        timeout_seconds: int = 30,
        execution_mode: str = "auto",
    ) -> Iterator[dict[str, Any]]:
        result = self.generate(messages, model=model)
        yield {"type": "token", "text": result.content}
        yield {"type": "done", "model_id": DEMO_MODEL_ID, "done_reason": "deterministic"}

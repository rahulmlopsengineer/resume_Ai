"""Unified inference service routing recruiter requests through the active AIProvider."""

from __future__ import annotations

from typing import Any, Iterator
from uuid import UUID

from sqlalchemy.orm import Session

from app.ai.providers.base import AIProviderError, InferenceResult
from app.ai.services.provider_service import build_provider, resolve_active_provider_state


def run_inference(
    session: Session,
    user_id: UUID,
    messages: list[dict[str, str]],
    *,
    provider_id: str | None = None,
    model_id: str | None = None,
    temperature: float = 0.0,
    max_tokens: int | None = None,
    context_length: int = 2048,
    timeout_seconds: int = 60,
    response_format: dict[str, Any] | None = None,
) -> InferenceResult:
    """Execute inference using the active (or explicitly requested) provider with no silent fallback."""
    active_pid, _ = resolve_active_provider_state(session, user_id)
    target_pid = provider_id or active_pid
    provider, meta = build_provider(session, user_id, target_pid, model_override=model_id)
    return provider.generate(
        messages,
        model=model_id or meta.get("selected_model"),
        temperature=temperature,
        max_tokens=max_tokens,
        context_length=context_length,
        timeout_seconds=timeout_seconds,
        response_format=response_format,
    )


def stream_inference(
    session: Session,
    user_id: UUID,
    messages: list[dict[str, str]],
    *,
    provider_id: str | None = None,
    model_id: str | None = None,
    temperature: float = 0.0,
    max_tokens: int | None = None,
    context_length: int = 2048,
    timeout_seconds: int = 60,
) -> tuple[str, str, bool, Iterator[dict[str, Any]]]:
    """Return (provider_id, model_id, is_cloud, event_iterator) for SSE streaming."""
    active_pid, _ = resolve_active_provider_state(session, user_id)
    target_pid = provider_id or active_pid
    provider, meta = build_provider(session, user_id, target_pid, model_override=model_id)
    chosen_model = str(model_id or meta.get("selected_model") or "")
    if not chosen_model and target_pid != "demo":
        raise AIProviderError(
            "MODEL_NOT_INSTALLED",
            f"No model selected for {provider.display_name}.",
            status_code=409,
            provider_id=target_pid,
        )
    iterator = provider.stream_generate(
        messages,
        model=chosen_model or None,
        temperature=temperature,
        max_tokens=max_tokens,
        context_length=context_length,
        timeout_seconds=timeout_seconds,
    )
    return provider.provider_id, chosen_model, provider.is_cloud, iterator

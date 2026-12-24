"""Unified AI provider interface and structured error contracts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Iterator


class AIProviderError(RuntimeError):
    """Actionable, non-silent provider error with machine-readable code."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 502,
        provider_id: str = "unknown",
        actionable_hint: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.provider_id = provider_id
        self.actionable_hint = actionable_hint

    def to_detail(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "provider": self.provider_id,
            "actionable_hint": self.actionable_hint,
        }


@dataclass(frozen=True)
class ProviderHealth:
    provider_id: str
    display_name: str
    status: str  # connected | disconnected | available | companion_required | error
    configured: bool
    is_cloud: bool
    selected_model: str | None = None
    available_models: list[str] = field(default_factory=list)
    message: str = ""
    error_code: str | None = None
    actionable_hint: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class InferenceResult:
    provider_id: str
    provider_label: str
    model_id: str
    content: str
    is_cloud: bool
    duration_ms: int
    prompt_tokens: int | None = None
    generated_tokens: int | None = None
    done_reason: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class AIProvider(ABC):
    provider_id: str
    display_name: str
    is_cloud: bool

    @abstractmethod
    def health_check(self) -> ProviderHealth:
        """Check provider connectivity and configuration without mutating state."""

    @abstractmethod
    def list_models(self) -> list[dict[str, Any]]:
        """Return available models for this provider."""

    @abstractmethod
    def is_model_available(self, model_id: str) -> bool:
        """Return True if model_id is usable by this provider right now."""

    @abstractmethod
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
        """Execute synchronous text or structured generation."""

    @abstractmethod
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
        """Stream token and completion events."""

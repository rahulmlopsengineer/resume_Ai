"""Request/response schemas for unified AI provider and inference APIs."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class GroqConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_key: str | None = Field(default=None, min_length=8, max_length=300)
    selected_model: str | None = Field(default=None, min_length=1, max_length=120)
    base_url: str | None = Field(default=None, max_length=300)
    timeout_seconds: int | None = Field(default=None, ge=1, le=120)


class GroqTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_key: str | None = Field(default=None, min_length=8, max_length=300)
    selected_model: str | None = Field(default=None, min_length=1, max_length=120)
    base_url: str | None = Field(default=None, max_length=300)


class ActiveProviderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_id: Literal["groq", "ollama", "demo"]
    model_id: str | None = Field(default=None, max_length=120)
    verify_availability: bool = True
    companion_verified: bool = False


class AIInferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1, max_length=4000)
    provider_id: Literal["groq", "ollama", "demo"] | None = None
    model_id: str | None = Field(default=None, max_length=120)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=1, le=8192)
    context_length: int = Field(default=2048, ge=512, le=128000)
    timeout_seconds: int = Field(default=60, ge=1, le=300)
    job_id: str | None = Field(default=None, max_length=36)
    system_prompt: str | None = Field(default=None, max_length=2000)
    metadata: dict[str, Any] = Field(default_factory=dict)

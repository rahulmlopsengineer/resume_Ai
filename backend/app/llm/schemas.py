from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1, max_length=4000)
    model_id: str | None = Field(default=None, max_length=120)
    job_id: str | None = Field(default=None, max_length=36)
    temperature: float = Field(default=0.0, ge=0, le=2)
    context_length: int = Field(default=2048, ge=512, le=32768)
    timeout_seconds: int | None = Field(default=None, ge=1, le=600)


class GenerateResponse(BaseModel):
    model_id: str
    response: str
    duration_ms: int
    done_reason: str | None = None
    prompt_tokens: int | None = None
    generated_tokens: int | None = None


class ModelControlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_id: str = Field(min_length=1, max_length=120)
    keep_alive_seconds: int = Field(default=300, ge=1, le=3600)


class RuntimeConfig(BaseModel):
    base_url: str
    model_id: str | None
    context_length: int = 4096
    temperature: float = 0
    timeout_seconds: int = 180
    keep_alive_seconds: int = 300
    max_concurrent_requests: int = 1
    execution_mode: Literal["auto", "cpu", "gpu"] = "auto"

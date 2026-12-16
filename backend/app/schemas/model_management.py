from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ModelFeatureAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feature: Literal["recruiter_chat", "natural_language_filtering", "semantic_matching"]


class ModelInstallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_id: str = Field(min_length=1, max_length=120)


class ModelConfigurationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feature: Literal["recruiter_chat", "natural_language_filtering", "semantic_matching"]
    context_length: int | None = Field(default=None, ge=512, le=128000)
    temperature: float | None = Field(default=None, ge=0, le=2)
    timeout_seconds: int | None = Field(default=None, ge=1, le=600)
    keep_alive_seconds: int | None = Field(default=None, ge=0, le=3600)
    max_concurrent_requests: int | None = Field(default=None, ge=1, le=4)
    execution_mode: Literal["auto", "cpu", "gpu"] | None = None
    semantic_threshold: float | None = Field(default=None, ge=0.4, le=0.99)


class ModelTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feature: Literal["recruiter_chat", "natural_language_filtering", "semantic_matching"] = "recruiter_chat"


class OCRModelInstallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: bool


class OCRProviderSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["legacy", "ocria-nano"]


class OCRTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resume_id: str = Field(min_length=36, max_length=36)

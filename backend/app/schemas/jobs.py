from uuid import UUID

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.entities import RequirementKind
from app.matching.skills import SENSITIVE_LINE


class RequirementCreate(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    kind: RequirementKind
    importance: int = Field(default=1, ge=1, le=5)

    @field_validator("text")
    @classmethod
    def reject_sensitive_criteria(cls, value: str) -> str:
        if SENSITIVE_LINE.search(value):
            raise ValueError(
                "Protected or personal attributes cannot be used as job requirements."
            )
        return value


class JobCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=20_000)
    created_by_id: UUID | None = None
    requirements: list[RequirementCreate] = Field(default_factory=list, max_length=100)


class JobRead(BaseModel):
    id: UUID
    title: str
    description: str
    model_config = ConfigDict(from_attributes=True)


class JobPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=20_000)
    requirements: list[RequirementCreate] | None = Field(default=None, max_length=100)


class FailedTaskRecoveryRequest(BaseModel):
    """Explicitly recover selected failed tasks or a category in one batch."""

    task_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=100)
    error_code: str | None = Field(default=None, min_length=1, max_length=64)
    limit: int = Field(default=100, ge=1, le=100)

    @model_validator(mode="after")
    def require_one_recovery_selector(self):
        if (self.task_ids is None) == (self.error_code is None):
            raise ValueError("Provide task_ids or error_code, but not both.")
        if self.task_ids is not None and len(set(self.task_ids)) != len(self.task_ids):
            raise ValueError("task_ids must not contain duplicates.")
        return self


class FailedTaskDeletionRequest(BaseModel):
    """Erase resume content for explicitly selected failed tasks in one batch."""

    task_ids: list[UUID] = Field(min_length=1, max_length=100)

    @field_validator("task_ids")
    @classmethod
    def unique_task_ids(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("task_ids must not contain duplicates.")
        return value


class JobRequirementRead(BaseModel):
    id: UUID
    text: str
    kind: RequirementKind
    importance: int

    model_config = ConfigDict(from_attributes=True)


class JobDetailRead(BaseModel):
    id: UUID
    title: str
    description: str
    created_at: datetime
    requirements: list[JobRequirementRead]

    model_config = ConfigDict(from_attributes=True)

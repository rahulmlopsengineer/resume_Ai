"""Validated, versioned job-side contract for matching against Resume CDM."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from app.matching.skills import SKILL_TAXONOMY


class JobSkillRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_text: str = Field(min_length=1, max_length=300)
    canonical_name: str | None = None
    aliases: list[str] = Field(default_factory=list)
    kind: Literal["required", "preferred"]
    importance: int = Field(ge=1, le=5)
    supported: bool

    @field_validator("canonical_name")
    @classmethod
    def require_approved_canonical(cls, value: str | None) -> str | None:
        if value is None:
            return None
        canonical = next((name for name in SKILL_TAXONOMY if name.casefold() == value.casefold()), None)
        if canonical is None:
            raise ValueError("Canonical skill is not in the approved ResumeAI taxonomy.")
        return canonical

    @field_validator("aliases")
    @classmethod
    def require_approved_aliases(cls, values: list[str], info) -> list[str]:
        canonical = info.data.get("canonical_name")
        if canonical is None:
            if values:
                raise ValueError("Unresolved skills cannot define aliases.")
            return values
        approved = {alias.casefold() for alias in SKILL_TAXONOMY[canonical]}
        if any(alias.casefold() not in approved for alias in values):
            raise ValueError("Skill alias is not an approved taxonomy alias.")
        return values

    @model_validator(mode="after")
    def support_flag_consistent(self):
        if self.supported != (self.canonical_name is not None):
            raise ValueError("supported must agree with whether the skill is taxonomy-resolved.")
        return self


class JobMatchingSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: str = "resumeai-job-matching-v1"
    job_id: str
    job_revision: int = Field(ge=1)
    source: dict[str, str]
    role: dict[str, Any]
    requirements: list[JobSkillRequirement] = Field(default_factory=list)
    experience_requirements: list[str] = Field(default_factory=list)
    education_requirements: list[str] = Field(default_factory=list)
    certification_requirements: list[str] = Field(default_factory=list)
    responsibilities: list[str] = Field(default_factory=list)
    matching_configuration: dict[str, bool]
    validation: dict[str, Any]


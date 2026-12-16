"""Stable, explicit CDM contracts shared by ResumeAI consumers."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

CDM_SCHEMA_VERSION = "resumeai-cdm-v1"


class EvidenceReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_text: str
    page_number: int | None = None
    start_offset: int | None = None
    end_offset: int | None = None
    section: str | None = None
    matched_text: str | None = None
    evidence_type: str | None = None


class SkillRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    canonical_name: str
    taxonomy_version: str | None = None
    evidence: list[EvidenceReference] = Field(default_factory=list)


class ResumeCDM(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: str = CDM_SCHEMA_VERSION
    cdm_schema_version: str = CDM_SCHEMA_VERSION
    entity_type: Literal["candidate_resume"] = "candidate_resume"
    candidate_id: str
    resume_id: str
    source_document_id: str
    revision: int = Field(ge=1)
    full_name: str | None = None
    contact_information: dict[str, Any] | None = None
    professional_summary: str | None = None
    personal_information: dict[str, Any] | None = None
    skills: list[SkillRecord] = Field(default_factory=list)
    education: list[dict[str, Any]] = Field(default_factory=list)
    work_experience: list[dict[str, Any]] = Field(default_factory=list)
    internships: list[dict[str, Any]] = Field(default_factory=list)
    projects: list[dict[str, Any]] = Field(default_factory=list)
    certifications: list[dict[str, Any]] = Field(default_factory=list)
    achievements: list[dict[str, Any]] = Field(default_factory=list)
    languages: list[dict[str, Any]] = Field(default_factory=list)
    extraction_metadata: dict[str, Any] = Field(default_factory=dict)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    source_fingerprint: str


class JobCDM(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cdm_schema_version: str = CDM_SCHEMA_VERSION
    schema_version: str = CDM_SCHEMA_VERSION
    entity_type: Literal["job"] = "job"
    job_id: str
    revision: int = Field(ge=1)
    job_title: str
    job_description: str
    required_skills: list[dict[str, Any]] = Field(default_factory=list)
    preferred_skills: list[dict[str, Any]] = Field(default_factory=list)
    experience_requirements: list[dict[str, Any]] = Field(default_factory=list)
    education_requirements: list[dict[str, Any]] = Field(default_factory=list)
    job_category: str | None = None
    location: str | None = None
    requirements: list[dict[str, Any]] = Field(default_factory=list)
    source_fingerprint: str


def schema_document() -> dict[str, Any]:
    return {
        "schema_version": CDM_SCHEMA_VERSION,
        "purpose": "Versioned, evidence-linked exchange format; not a hiring score or proficiency assertion.",
        "models": {
            "resume": ResumeCDM.model_json_schema(),
            "job": JobCDM.model_json_schema(),
        },
        "evidence_fields": [
            "source_text",
            "page_number",
            "start_offset",
            "end_offset",
            "section",
        ],
        "normalization_policy": "Only taxonomy-backed aliases are canonicalized; source text and evidence offsets are retained.",
    }

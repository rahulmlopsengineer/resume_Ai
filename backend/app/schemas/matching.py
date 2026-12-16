from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class MatchAnalysisRead(BaseModel):
    analysis_id: UUID | None = None
    run_id: UUID | None = None
    application_id: UUID
    resume_id: UUID
    job_schema_revision: int | None = None
    resume_cdm_revision: int | None = None
    job_schema_provider: str | None = None
    job_schema_model: str | None = None
    job_schema_prompt_version: str | None = None
    analysis_status: str
    algorithm_version: str
    feature_version: str
    sklearn_version: str
    lexical_similarity: float | None
    required_skill_coverage: float | None
    preferred_skill_coverage: float | None
    required_skill_requirements_evaluable: int
    preferred_skill_requirements_evaluable: int
    requirements_not_evaluable: int
    requirements_blocked_sensitive: int
    matched_requirements: list[dict[str, Any]] = Field(default_factory=list)
    unresolved_requirements: list[dict[str, Any]] = Field(default_factory=list)
    skill_evidence: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    interpretation: str
    input_fingerprint: str
    vectorizer_config: dict[str, Any]
    created_at: str | None = None
    is_stale: bool = False
    stale_reasons: list[str] = Field(default_factory=list)


class MatchingRunRead(BaseModel):
    run_id: UUID
    job_id: UUID
    analyzed_count: int
    skipped_resume_count: int
    processed_in_run_count: int = 0
    eligible_resume_count: int = 0
    remaining_completed_count: int = 0
    pending_processing_count: int = 0
    failed_processing_count: int = 0
    matching_method: str = "baseline"
    total_resume_count: int = 0
    analyses: list[MatchAnalysisRead]


class JobMatchingAnalysesRead(BaseModel):
    job_id: UUID
    run_id: UUID | None
    limit: int
    offset: int
    total: int
    analyses: list[MatchAnalysisRead]


class CandidateMatchingAnalysesRead(BaseModel):
    candidate_id: UUID
    analyses: list[MatchAnalysisRead]

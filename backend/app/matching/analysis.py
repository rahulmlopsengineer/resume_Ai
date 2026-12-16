from dataclasses import dataclass
from hashlib import sha256
import json
from typing import Any

from app.matching.baseline import ALGORITHM_VERSION, VECTOR_CONFIG, tfidf_similarities
from app.matching.embeddings import (
    DEFAULT_SEMANTIC_THRESHOLD,
    EMBEDDING_ADAPTER_VERSION,
    EmbeddingProvider,
    semantic_review_candidates,
)
from app.matching.features import FEATURE_VERSION, analyze_requirements
from app.matching.skills import SKILL_TAXONOMY_VERSION
from app.cdm.models import CDM_SCHEMA_VERSION


@dataclass(frozen=True)
class ResumeMatchInput:
    resume_id: str
    application_id: str
    extraction_id: str
    cleaned_text: str
    page_data: list[dict[str, Any]]
    extraction_status: str
    extraction_warnings: list[str]
    parser_version: str
    cleaning_version: str
    cdm_skill_mentions: dict[str, list[dict[str, Any]]] | None = None


def corpus_fingerprint(resumes: list[ResumeMatchInput]) -> str:
    eligible = sorted(
        (resume for resume in resumes if resume.extraction_status == "completed" and resume.cleaned_text.strip()),
        key=lambda resume: (resume.resume_id, resume.extraction_id),
    )
    return sha256(json.dumps([
        {
            "resume_id": resume.resume_id,
            "extraction_id": resume.extraction_id,
            "text_sha256": sha256(resume.cleaned_text.encode("utf-8")).hexdigest(),
        }
        for resume in eligible
    ], sort_keys=True).encode("utf-8")).hexdigest()


def analyze_job_resumes(
    job_description: str, requirements: list[Any], resumes: list[ResumeMatchInput],
    job_schema_metadata: dict[str, Any] | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    semantic_threshold: float = DEFAULT_SEMANTIC_THRESHOLD,
    semantic_requested: bool = False,
    tfidf_corpus: list[ResumeMatchInput] | None = None,
) -> list[dict[str, Any]]:
    """Produce separate lexical and mention-evidence signals for each usable resume."""
    job_text = "\n".join(
        [job_description, *(requirement.text for requirement in requirements)]
    )
    eligible = [
        resume
        for resume in resumes
        if resume.extraction_status == "completed" and resume.cleaned_text.strip()
    ]
    corpus = tfidf_corpus if tfidf_corpus is not None else eligible
    corpus_eligible = [resume for resume in corpus if resume.extraction_status == "completed" and resume.cleaned_text.strip()]
    similarity = tfidf_similarities(job_text, [resume.cleaned_text for resume in corpus_eligible])
    scores_by_resume = {
        resume.resume_id: similarity.scores[index]
        for index, resume in enumerate(corpus_eligible)
    }
    corpus_fp = corpus_fingerprint(corpus_eligible)
    output = []
    for resume in resumes:
        text_available = resume in eligible
        requirement_result = analyze_requirements(
            requirements,
            resume.page_data,
            resume.cleaned_text,
            text_available,
            None,
        )
        warnings = list(resume.extraction_warnings)
        semantic_metadata: dict[str, Any] = {
            "requested": semantic_requested or embedding_provider is not None,
            "status": "available"
            if embedding_provider is not None
            else ("unavailable" if semantic_requested else "not_requested"),
            "provider": getattr(embedding_provider, "provider", None),
            "model": getattr(embedding_provider, "model", None),
            "model_version": getattr(embedding_provider, "version", None),
            "adapter_version": EMBEDDING_ADAPTER_VERSION,
            "threshold": semantic_threshold if embedding_provider is not None else None,
        }
        if embedding_provider is not None and text_available:
            unresolved_ids = {
                item["requirement_id"]
                for item in requirement_result["unresolved_requirements"]
                if item.get("status") not in {"blocked_sensitive_requirement", "unavailable"}
                and not item.get("negative_evidence")
            }
            unresolved_for_review = [
                requirement
                for requirement in requirements
                if str(requirement.id) in unresolved_ids
            ]
            try:
                candidates = semantic_review_candidates(
                    unresolved_for_review,
                    resume.page_data,
                    resume.cleaned_text,
                    embedding_provider,
                    threshold=semantic_threshold,
                )
                for item in requirement_result["unresolved_requirements"]:
                    suggestions = [
                        candidate
                        for candidate in candidates
                        if candidate["requirement_id"] == item["requirement_id"]
                    ]
                    if suggestions:
                        item["semantic_review_candidates"] = suggestions
            except Exception:
                # Provider errors never prevent the versioned lexical baseline from completing.
                semantic_metadata["status"] = "unavailable"
                warnings.append("SEMANTIC_PROVIDER_UNAVAILABLE_TFIDF_FALLBACK")
        elif embedding_provider is not None:
            semantic_metadata["status"] = "unavailable_no_resume_text"
        elif semantic_requested:
            warnings.append("SEMANTIC_PROVIDER_UNAVAILABLE_TFIDF_FALLBACK")
        if not text_available:
            warnings.append("EXTRACTION_TEXT_UNAVAILABLE")
        if text_available:
            warnings.extend(similarity.warnings)
        fingerprint_data = {
            "job_description": job_description,
            "requirements": [
                {"text": req.text, "kind": req.kind.value, "importance": req.importance}
                for req in requirements
            ],
            "resume_id": resume.resume_id,
            "extraction_id": resume.extraction_id,
            "parser_version": resume.parser_version,
            "cleaning_version": resume.cleaning_version,
            "algorithm_version": ALGORITHM_VERSION,
            "feature_version": FEATURE_VERSION,
            "skill_taxonomy_version": SKILL_TAXONOMY_VERSION,
            "cdm_schema_version": CDM_SCHEMA_VERSION
            if resume.cdm_skill_mentions is not None
            else None,
            "vectorizer_config": VECTOR_CONFIG,
            "corpus_fingerprint": corpus_fp,
            "job_schema": job_schema_metadata or {},
            "semantic_matching": semantic_metadata,
        }
        fingerprint = sha256(
            json.dumps(fingerprint_data, sort_keys=True, ensure_ascii=False).encode(
                "utf-8"
            )
        ).hexdigest()
        output.append(
            {
                "application_id": resume.application_id,
                "resume_id": resume.resume_id,
                "extraction_id": resume.extraction_id,
                "analysis_status": "complete"
                if text_available
                else "insufficient_text",
                "lexical_similarity": scores_by_resume.get(resume.resume_id),
                "required_skill_coverage": requirement_result[
                    "required_skill_coverage"
                ],
                "preferred_skill_coverage": requirement_result[
                    "preferred_skill_coverage"
                ],
                "required_skill_requirements_evaluable": requirement_result[
                    "required_skill_requirements_evaluable"
                ],
                "preferred_skill_requirements_evaluable": requirement_result[
                    "preferred_skill_requirements_evaluable"
                ],
                "requirements_not_evaluable": requirement_result[
                    "requirements_not_evaluable"
                ],
                "requirements_blocked_sensitive": requirement_result[
                    "requirements_blocked_sensitive"
                ],
                "matched_requirements": requirement_result["matched_requirements"],
                "unresolved_requirements": requirement_result[
                    "unresolved_requirements"
                ],
                "skill_evidence": requirement_result["skill_evidence"],
                "negative_skill_evidence": requirement_result["negative_skill_evidence"],
                "interpretation": requirement_result["interpretation"],
                "warnings": sorted(set(warnings)),
                "input_fingerprint": fingerprint,
                "algorithm_version": ALGORITHM_VERSION,
                "feature_version": FEATURE_VERSION,
                "sklearn_version": similarity.sklearn_version,
                "vectorizer_config": {
                    **similarity.vectorizer_config,
                    "skill_taxonomy_version": SKILL_TAXONOMY_VERSION,
                    "matching_methods": [
                        "tfidf_cosine",
                        "canonical_skill_alias",
                        *(
                            ["semantic_embedding_review_candidates"]
                            if semantic_metadata["status"] == "available"
                            else []
                        ),
                    ],
                    "semantic_matching": semantic_metadata,
                    "corpus_fingerprint": corpus_fp,
                },
                "job_schema": job_schema_metadata or {},
            }
        )
    return output

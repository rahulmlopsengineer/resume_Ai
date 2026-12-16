from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.matching.analysis import ResumeMatchInput, analyze_job_resumes, corpus_fingerprint
from app.matching.baseline import ALGORITHM_VERSION
from app.matching.embeddings import DEFAULT_SEMANTIC_THRESHOLD, OllamaEmbeddingProvider
from app.cdm.service import resume_cdm, skill_mentions_from_cdm
from app.models.entities import (
    Application,
    Job,
    JobRequirement,
    MatchAnalysis,
    ProcessingBatch,
    ProcessingTask,
    Resume,
    ResumeExtraction,
    StructuredResume,
    CDMSnapshot,
    TaskStatus,
)
from app.services.job_matching_schema import current_schema
from app.services.model_management import active_embedding_configuration


class AnalysisCorpusChanged(ValueError):
    """An explicit analysis run cannot mix different applicant corpora."""


def run_job_analysis(
    session: Session,
    job: Job,
    requirements_override: list | None = None,
    run_id: UUID | None = None,
    batch_size: int | None = None,
    matching_method: str = "baseline",
) -> dict:
    run_id = run_id or uuid4()
    requirements = (
        requirements_override
        if requirements_override is not None
        else session.scalars(
            select(JobRequirement)
            .where(JobRequirement.job_id == job.id)
            .order_by(JobRequirement.kind, JobRequirement.id)
        ).all()
    )
    already_analyzed = select(MatchAnalysis.resume_id).where(
        MatchAnalysis.run_id == run_id
    )
    query = (
        select(Application, Resume, ResumeExtraction, StructuredResume)
        .join(Resume, Resume.candidate_id == Application.candidate_id)
        .join(ResumeExtraction, ResumeExtraction.resume_id == Resume.id)
        .outerjoin(StructuredResume, StructuredResume.resume_id == Resume.id)
        .where(
            Application.job_id == job.id,
            Resume.processing_status == TaskStatus.COMPLETED.value,
            ~Resume.id.in_(already_analyzed),
        )
        .order_by(Application.created_at, Resume.uploaded_at)
    )
    if batch_size is not None:
        query = query.limit(batch_size)
    rows = session.execute(query).all()
    corpus_rows = session.execute(
        select(Application, Resume, ResumeExtraction, StructuredResume)
        .join(Resume, Resume.candidate_id == Application.candidate_id)
        .join(ResumeExtraction, ResumeExtraction.resume_id == Resume.id)
        .outerjoin(StructuredResume, StructuredResume.resume_id == Resume.id)
        .where(
            Application.job_id == job.id,
            Resume.processing_status == TaskStatus.COMPLETED.value,
            ResumeExtraction.extraction_status == "completed",
            ResumeExtraction.cleaned_text != "",
        )
        .order_by(Application.created_at, Resume.uploaded_at)
    ).all()
    total_resume_count = (
        session.scalar(
            select(func.count(Resume.id))
            .join(Application, Application.candidate_id == Resume.candidate_id)
            .where(Application.job_id == job.id)
        )
        or 0
    )

    def make_input(row) -> ResumeMatchInput:
        application, resume, extraction, structured = row
        return ResumeMatchInput(
            resume_id=str(resume.id),
            application_id=str(application.id),
            extraction_id=str(extraction.id),
            cleaned_text=extraction.cleaned_text,
            page_data=extraction.page_data,
            extraction_status=extraction.extraction_status,
            extraction_warnings=extraction.warnings,
            parser_version=extraction.parser_version,
            cleaning_version=extraction.cleaning_version,
            cdm_skill_mentions=(
                skill_mentions_from_cdm(
                    resume_cdm(session, resume, resume.candidate_id)
                )
                or None
            )
            if structured and structured.processing_status == "completed"
            else None,
        )

    inputs = [make_input(row) for row in rows]
    corpus_inputs = [make_input(row) for row in corpus_rows]
    current_corpus_fingerprint = corpus_fingerprint(corpus_inputs)
    if run_id is not None:
        previous = session.scalar(
            select(MatchAnalysis).where(MatchAnalysis.run_id == run_id).limit(1)
        )
        previous_corpus_fingerprint = (
            previous.vectorizer_config.get("corpus_fingerprint")
            if previous and isinstance(previous.vectorizer_config, dict)
            else None
        )
        if previous and (
            previous.algorithm_version != ALGORITHM_VERSION
            or not previous_corpus_fingerprint
            or previous_corpus_fingerprint != current_corpus_fingerprint
        ):
            raise AnalysisCorpusChanged(
                "This analysis run uses an older algorithm or a different eligible resume corpus. Start a new run so every TF-IDF score uses the same corpus and version."
            )
    job_schema, job_schema_row = current_schema(session, job)
    # Match the immutable schema revision against existing CDM evidence using the
    # existing deterministic matcher and unchanged TF-IDF calculation.
    schema_requirements = requirements if requirements_override is not None else [
        req for req in requirements
        if any(item.source_text == req.text and item.kind == req.kind.value for item in job_schema.requirements)
    ]
    schema_metadata = {
        "revision": job_schema.job_revision,
        "schema_version": job_schema.schema_version,
        "source_fingerprint": job_schema.source["source_fingerprint"],
        "provider": job_schema_row.model_provider if job_schema_row else "deterministic",
        "model": job_schema_row.model_name if job_schema_row else None,
        "prompt_version": job_schema_row.prompt_version if job_schema_row else "job-requirements-v1",
    }
    embedding_configuration = (
        active_embedding_configuration(session) if matching_method == "combined" else None
    )
    embedding_provider = None
    semantic_threshold = DEFAULT_SEMANTIC_THRESHOLD
    if embedding_configuration is not None:
        semantic_threshold = float(
            embedding_configuration.get("semantic_threshold", semantic_threshold)
        )
        embedding_provider = OllamaEmbeddingProvider(
            embedding_configuration["base_url"],
            embedding_configuration["model"],
            float(embedding_configuration["timeout_seconds"]),
            version=embedding_configuration.get("model_version"),
        )
    results = analyze_job_resumes(
        job.description,
        schema_requirements,
        inputs,
        schema_metadata,
        embedding_provider=embedding_provider,
        semantic_threshold=semantic_threshold,
        semantic_requested=matching_method == "combined",
        tfidf_corpus=corpus_inputs,
    )
    for result in results:
        cdm_snapshot = session.scalar(
            select(CDMSnapshot).where(
                CDMSnapshot.entity_type == "candidate_resume",
                CDMSnapshot.entity_id == result["resume_id"],
            ).order_by(CDMSnapshot.revision.desc()).limit(1)
        )
        result.update({
            "job_schema_revision": job_schema.job_revision,
            "resume_cdm_revision": cdm_snapshot.revision if cdm_snapshot else None,
            "job_schema_provider": schema_metadata["provider"],
            "job_schema_model": schema_metadata["model"],
            "job_schema_prompt_version": schema_metadata["prompt_version"],
        })
        structured_row = next(
            (row[3] for row in rows if str(row[1].id) == result["resume_id"]), None
        )
        experience_evidence_count = (
            structured_row.work_experience_evidence_count if structured_row else 0
        )
        session.add(
            MatchAnalysis(
                run_id=run_id,
                application_id=UUID(result["application_id"]),
                resume_id=UUID(result["resume_id"]),
                extraction_id=UUID(result["extraction_id"]),
                job_schema_id=job_schema_row.id if job_schema_row else None,
                job_schema_revision=job_schema.job_revision,
                resume_cdm_revision=cdm_snapshot.revision if cdm_snapshot else None,
                job_schema_provider=schema_metadata["provider"],
                job_schema_model=schema_metadata["model"],
                job_schema_prompt_version=schema_metadata["prompt_version"],
                analysis_status=result["analysis_status"],
                algorithm_version=result["algorithm_version"],
                feature_version=result["feature_version"],
                sklearn_version=result["sklearn_version"],
                lexical_similarity=result["lexical_similarity"],
                required_skill_coverage=result["required_skill_coverage"],
                preferred_skill_coverage=result["preferred_skill_coverage"],
                required_skill_requirements_evaluable=result[
                    "required_skill_requirements_evaluable"
                ],
                preferred_skill_requirements_evaluable=result[
                    "preferred_skill_requirements_evaluable"
                ],
                requirements_not_evaluable=result["requirements_not_evaluable"],
                requirements_blocked_sensitive=result["requirements_blocked_sensitive"],
                experience_evidence_count=experience_evidence_count,
                # This legacy column represented mention coverage, not evidence
                # completeness. Keep it null so clients cannot misread it.
                evidence_completeness=None,
                matched_requirements=result["matched_requirements"],
                unresolved_requirements=result["unresolved_requirements"],
                skill_evidence=result["skill_evidence"],
                warnings=result["warnings"],
                interpretation=result["interpretation"],
                input_fingerprint=result["input_fingerprint"],
                vectorizer_config=result["vectorizer_config"],
            )
        )
    session.commit()
    analyzed_in_run_count = (
        session.scalar(
            select(func.count(MatchAnalysis.id))
            .join(Application, MatchAnalysis.application_id == Application.id)
            .where(Application.job_id == job.id, MatchAnalysis.run_id == run_id)
        )
        or 0
    )
    eligible_resume_count = (
        session.scalar(
            select(func.count(ResumeExtraction.id))
            .join(Resume, ResumeExtraction.resume_id == Resume.id)
            .join(Application, Application.candidate_id == Resume.candidate_id)
            .where(
                Application.job_id == job.id,
                Resume.processing_status == TaskStatus.COMPLETED.value,
                ResumeExtraction.cleaned_text != "",
            )
        )
        or 0
    )
    pending_processing_count = (
        session.scalar(
            select(func.count(ProcessingTask.id))
            .join(ProcessingBatch, ProcessingTask.batch_id == ProcessingBatch.id)
            .where(
                ProcessingBatch.job_id == job.id,
                ProcessingTask.status.in_(
                    [TaskStatus.QUEUED, TaskStatus.RETRYING, TaskStatus.PROCESSING]
                ),
            )
        )
        or 0
    )
    failed_processing_count = (
        session.scalar(
            select(func.count(ProcessingTask.id))
            .join(ProcessingBatch, ProcessingTask.batch_id == ProcessingBatch.id)
            .where(
                ProcessingBatch.job_id == job.id,
                ProcessingTask.status == TaskStatus.FAILED,
            )
        )
        or 0
    )
    return {
        "run_id": str(run_id),
        "job_id": str(job.id),
        "matching_method": matching_method,
        "analyzed_count": len(results),
        "skipped_resume_count": max(total_resume_count - eligible_resume_count, 0),
        "processed_in_run_count": analyzed_in_run_count,
        "eligible_resume_count": eligible_resume_count,
        "remaining_completed_count": max(
            eligible_resume_count - analyzed_in_run_count, 0
        ),
        "pending_processing_count": pending_processing_count,
        "failed_processing_count": failed_processing_count,
        "total_resume_count": total_resume_count,
        "analyses": [analysis_dict(result) for result in results],
    }


def analysis_dict(result: dict) -> dict:
    return result


def persisted_analysis_dict(analysis: MatchAnalysis) -> dict:
    return {
        "analysis_id": str(analysis.id),
        "run_id": str(analysis.run_id),
        "application_id": str(analysis.application_id),
        "resume_id": str(analysis.resume_id),
        "job_schema_revision": analysis.job_schema_revision,
        "resume_cdm_revision": analysis.resume_cdm_revision,
        "job_schema_provider": analysis.job_schema_provider,
        "job_schema_model": analysis.job_schema_model,
        "job_schema_prompt_version": analysis.job_schema_prompt_version,
        "analysis_status": analysis.analysis_status,
        "algorithm_version": analysis.algorithm_version,
        "feature_version": analysis.feature_version,
        "sklearn_version": analysis.sklearn_version,
        "lexical_similarity": analysis.lexical_similarity,
        "required_skill_coverage": analysis.required_skill_coverage,
        "preferred_skill_coverage": analysis.preferred_skill_coverage,
        "required_skill_requirements_evaluable": analysis.required_skill_requirements_evaluable,
        "preferred_skill_requirements_evaluable": analysis.preferred_skill_requirements_evaluable,
        "requirements_not_evaluable": analysis.requirements_not_evaluable,
        "requirements_blocked_sensitive": analysis.requirements_blocked_sensitive,
        "experience_evidence_count": analysis.experience_evidence_count,
        "evidence_completeness": analysis.evidence_completeness,
        "matched_requirements": analysis.matched_requirements,
        "unresolved_requirements": analysis.unresolved_requirements,
        "skill_evidence": analysis.skill_evidence,
        "warnings": analysis.warnings,
        "interpretation": analysis.interpretation,
        "input_fingerprint": analysis.input_fingerprint,
        "vectorizer_config": analysis.vectorizer_config,
        "created_at": analysis.created_at.isoformat(),
    }

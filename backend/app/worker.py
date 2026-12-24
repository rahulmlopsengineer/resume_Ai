import logging
import re
import signal
import time
import traceback
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.db.base import SessionLocal, engine
from app.ingestion.cleaner import CLEANING_VERSION, clean_text
from app.ingestion.parser import DocumentParseError, parse_document
from app.ingestion.storage import delete_object, local_processing_path
from app.models.entities import (
    Application,
    MatchAnalysis,
    ModelFeatureSetting,
    ProcessingBatch,
    ProcessingTask,
    Resume,
    ResumeExtraction,
    StructuredResume,
    TaskStatus,
)
from app.ingestion.structurer import normalize_resume

logger = logging.getLogger("resumeai.worker")
DUPLICATE_COMPARISON_LIMIT = 200
DUPLICATE_SIMILARITY_THRESHOLD = 0.90
_SAFE_SCHEMA_KEYS = frozenset(
    {
        "schema_version", "extraction_metadata", "parser", "processing_status",
        "internships", "projects", "work_experience", "education",
        "certifications", "page_data", "cleaned_text", "parser_version",
        "extraction_status", "text", "page_number",
    }
)


def _safe_failure_message(exc: Exception) -> str:
    """Return a bounded diagnostic without leaking document or storage data."""
    if isinstance(exc, KeyError):
        key = exc.args[0] if exc.args else None
        if isinstance(key, str) and key in _SAFE_SCHEMA_KEYS:
            return f"Missing expected field: {key}"
        return "Missing an unexpected field."
    return "Unexpected processing error."


def _traceback_locations(exc: Exception) -> str:
    """Describe code locations only; omit source lines, locals, and full paths."""
    frames = traceback.extract_tb(exc.__traceback__)
    return " > ".join(
        f"{frame.filename.rsplit('/', 1)[-1].rsplit(chr(92), 1)[-1]}:{frame.lineno}:{frame.name}"
        for frame in frames[-8:]
    ) or "unavailable"


def _failure_policy(exc: Exception, attempt_count: int) -> tuple[str, bool]:
    """Classify worker failures and retry only errors that may recover on retry."""
    if isinstance(exc, KeyError):
        return "CDM_SCHEMA_ERROR", False
    if isinstance(exc, FileNotFoundError):
        return "STORAGE_OBJECT_MISSING", False
    if isinstance(exc, PermissionError):
        return "STORAGE_ACCESS_DENIED", False
    if isinstance(exc, (TimeoutError, ConnectionError, SQLAlchemyError)):
        return "TRANSIENT_PROCESSING_ERROR", attempt_count < settings.max_task_attempts
    return "PROCESSING_ERROR", attempt_count < settings.max_task_attempts


def _resume_shingles(text: str) -> set[tuple[str, ...]]:
    tokens = re.findall(r"[\w.+#-]+", text.casefold())
    if len(tokens) < 5:
        return {tuple(tokens)} if tokens else set()
    return {tuple(tokens[index : index + 5]) for index in range(len(tokens) - 4)}


def _shingle_similarity(
    left: set[tuple[str, ...]], right: set[tuple[str, ...]]
) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def process_one() -> bool:
    with SessionLocal() as session:
        now = datetime.now(timezone.utc)
        timeout_at = now - timedelta(seconds=settings.worker_task_timeout_seconds)
        stale = session.scalars(
            select(ProcessingTask).where(
                ProcessingTask.status == TaskStatus.PROCESSING,
                ProcessingTask.started_at < timeout_at,
            )
        ).all()
        for expired in stale:
            if expired.attempt_count < settings.max_task_attempts:
                expired.status = TaskStatus.RETRYING
                expired.available_at = now
                expired.error_code = "WORKER_LEASE_EXPIRED"
                expired.error_message_safe = (
                    "The previous worker stopped before completing this task."
                )
            else:
                expired.status = TaskStatus.FAILED
                expired.completed_at = now
                expired.error_code = "WORKER_LEASE_EXPIRED"
                expired.error_message_safe = (
                    "The task exceeded its retry limit after a worker interruption."
                )
            resume = session.get(Resume, expired.resume_id)
            if resume is not None:
                resume.processing_status = expired.status.value
        if stale:
            session.commit()
        task = session.scalar(
            select(ProcessingTask)
            .where(
                ProcessingTask.status.in_([TaskStatus.QUEUED, TaskStatus.RETRYING]),
                ProcessingTask.available_at <= now,
            )
            .order_by(ProcessingTask.available_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if task is None:
            return False
        task.status = TaskStatus.PROCESSING
        task.started_at = now
        task.attempt_count += 1
        task.error_code = None
        task.error_message_safe = None
        resume = session.get(Resume, task.resume_id)
        ocr_setting = session.get(ModelFeatureSetting, "resume_ocr")
        if ocr_setting is not None and ocr_setting.enabled and ocr_setting.model_id in {"legacy", "ocria-nano"}:
            settings.resume_ocr_backend = ocr_setting.model_id
        resume.processing_status = TaskStatus.PROCESSING.value
        session.commit()
        task_id, resume_id, key = task.id, resume.id, resume.storage_key

    stage = "load_document"
    attempt_count = 0
    try:
        with local_processing_path(key) as source_path:
            stage = "parse_document"
            result = parse_document(source_path)
        stage = "clean_text"
        cleaned = clean_text(result.text)
        status = result.status
        extraction = {
            "extracted_text": result.text,
            "cleaned_text": cleaned,
            "page_data": [
                {
                    "page_number": item.page_number,
                    "text": item.text,
                    "start_offset": 0,
                    "end_offset": len(item.text),
                    "extraction_provider": item.extraction_provider,
                    "model_version": item.model_version,
                    "confidence": item.confidence,
                }
                for item in result.pages
            ],
            "parser_version": result.parser_version,
            "cleaning_version": CLEANING_VERSION,
            "extraction_status": status,
            "warnings": list(result.warnings),
            "processing_duration_ms": result.processing_duration_ms,
        }
        stage = "persist_extraction"
        with SessionLocal() as session:
            task = session.get(ProcessingTask, task_id)
            resume = session.get(Resume, resume_id)
            existing = session.scalar(
                select(ResumeExtraction).where(ResumeExtraction.resume_id == resume_id)
            )
            if existing is None:
                existing = ResumeExtraction(resume_id=resume_id, **extraction)
                session.add(existing)
            else:
                for field, value in extraction.items():
                    setattr(existing, field, value)
            session.flush()
            stage = "normalize_resume"
            structured = normalize_resume(
                extraction["page_data"],
                extraction["cleaned_text"],
                page_count=len(extraction["page_data"]),
                parser_version=extraction["parser_version"],
                processing_status=extraction["extraction_status"],
            )
            stage = "merge_extraction_metadata"
            structured["extraction_metadata"].update(result.extraction_metadata)
            structured_record = session.scalar(
                select(StructuredResume).where(StructuredResume.resume_id == resume_id)
            )
            stage = "persist_structured_resume"
            if structured_record is None:
                structured_record = StructuredResume(
                    resume_id=resume_id,
                    extraction_id=existing.id,
                    schema_version=structured["schema_version"],
                    parser_name=structured["extraction_metadata"]["parser"],
                    processing_status=structured["extraction_metadata"][
                        "processing_status"
                    ],
                    internship_evidence_count=len(structured["internships"]),
                    project_evidence_count=len(structured["projects"]),
                    work_experience_evidence_count=len(structured["work_experience"]),
                    education_evidence_count=len(structured["education"]),
                    certification_evidence_count=len(structured["certifications"]),
                    structured_data=structured,
                )
                session.add(structured_record)
            else:
                structured_record.extraction_id = existing.id
                structured_record.schema_version = structured["schema_version"]
                structured_record.parser_name = structured["extraction_metadata"][
                    "parser"
                ]
                structured_record.processing_status = structured["extraction_metadata"][
                    "processing_status"
                ]
                structured_record.internship_evidence_count = len(
                    structured["internships"]
                )
                structured_record.project_evidence_count = len(structured["projects"])
                structured_record.work_experience_evidence_count = len(
                    structured["work_experience"]
                )
                structured_record.education_evidence_count = len(
                    structured["education"]
                )
                structured_record.certification_evidence_count = len(
                    structured["certifications"]
                )
                structured_record.structured_data = structured
            stage = "duplicate_detection"
            task.status = TaskStatus.COMPLETED
            task.completed_at = datetime.now(timezone.utc)
            resume.processing_status = TaskStatus.COMPLETED.value
            if resume.duplicate_of_resume_id is None and cleaned.strip():
                job_id = session.scalar(
                    select(ProcessingBatch.job_id)
                    .join(ProcessingTask, ProcessingTask.batch_id == ProcessingBatch.id)
                    .where(ProcessingTask.id == task_id)
                )
                current_shingles = _resume_shingles(cleaned)
                others = session.execute(
                    select(Resume, ResumeExtraction.cleaned_text)
                    .join(Application, Application.candidate_id == Resume.candidate_id)
                    .join(ResumeExtraction, ResumeExtraction.resume_id == Resume.id)
                    .where(
                        Application.job_id == job_id,
                        Resume.id != resume_id,
                        Resume.processing_status == TaskStatus.COMPLETED.value,
                    )
                    .order_by(Resume.uploaded_at.desc())
                    .limit(DUPLICATE_COMPARISON_LIMIT)
                ).all()
                for other_resume, other_text in others:
                    other_shingles = _resume_shingles(other_text)
                    if (
                        min(len(current_shingles), len(other_shingles)) >= 20
                        and _shingle_similarity(current_shingles, other_shingles)
                        >= DUPLICATE_SIMILARITY_THRESHOLD
                    ):
                        resume.duplicate_of_resume_id = other_resume.id
                        break
            session.commit()
        logger.info(
            "resume_task_completed task_id=%s processing_duration_ms=%s",
            task_id,
            result.processing_duration_ms,
        )
    except DocumentParseError as exc:
        with SessionLocal() as session:
            task = session.get(ProcessingTask, task_id)
            attempt_count = task.attempt_count
        logger.error(
            "resume_task_failed task_id=%s stage=%s error_code=%s error_type=%s error_message=%s traceback=%s attempt=%s final_status=%s",
            task_id,
            stage,
            exc.code,
            type(exc).__name__,
            exc.safe_message,
            _traceback_locations(exc.__cause__ or exc),
            attempt_count,
            TaskStatus.FAILED.value,
        )
        _record_failure(task_id, resume_id, exc.code, exc.safe_message, retry=False)
    except Exception as exc:
        # Log task identifiers only; never log filenames, contents, or parser exception text.
        with SessionLocal() as session:
            task = session.get(ProcessingTask, task_id)
            attempt_count = task.attempt_count
        error_code, retry = _failure_policy(exc, attempt_count)
        final_status = TaskStatus.RETRYING.value if retry else TaskStatus.FAILED.value
        logger.error(
            "resume_task_failed task_id=%s stage=%s error_code=%s error_type=%s error_message=%s traceback=%s attempt=%s final_status=%s",
            task_id,
            stage,
            error_code,
            type(exc).__name__,
            _safe_failure_message(exc),
            _traceback_locations(exc),
            attempt_count,
            final_status,
        )
        _record_failure(
            task_id,
            resume_id,
            error_code,
            "Document processing failed.",
            retry=retry,
        )
    return True


def delete_resume_data(session, resume: Resume) -> None:
    """Erase resume content while retaining application and recruiter review history."""
    resume_id, storage_key = resume.id, resume.storage_key
    session.execute(
        update(Resume)
        .where(Resume.duplicate_of_resume_id == resume_id)
        .values(duplicate_of_resume_id=None)
    )
    session.execute(delete(MatchAnalysis).where(MatchAnalysis.resume_id == resume_id))
    session.execute(
        delete(ResumeExtraction).where(ResumeExtraction.resume_id == resume_id)
    )
    session.execute(
        delete(StructuredResume).where(StructuredResume.resume_id == resume_id)
    )
    if storage_key == "deleted":
        resume.storage_key = "deleted"
    resume.content_sha256 = ""
    resume.original_filename = "deleted"
    resume.processing_status = TaskStatus.DELETED.value
    for task in session.scalars(
        select(ProcessingTask).where(ProcessingTask.resume_id == resume_id)
    ):
        task.status = TaskStatus.DELETED
        task.error_code = "RESUME_DELETED"
        task.error_message_safe = (
            "Resume content was deleted under the configured retention policy."
        )
    session.commit()
    if storage_key != "deleted":
        try:
            delete_object(storage_key)
        except Exception as exc:
            # The resume is already inaccessible in the database; the worker retries
            # pending object deletion in a later retention sweep.
            logger.error(
                "resume_storage_deletion_failed resume_id=%s error_category=%s",
                resume_id,
                type(exc).__name__,
            )
            return
        persisted = session.get(Resume, resume_id)
        if (
            persisted is not None
            and persisted.processing_status == TaskStatus.DELETED.value
        ):
            persisted.storage_key = "deleted"
            session.commit()


def expire_retained_resumes() -> int:
    if settings.resume_retention_days <= 0:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.resume_retention_days)
    with SessionLocal() as session:
        expired = session.scalars(
            select(Resume).where(
                or_(
                    and_(
                        Resume.uploaded_at < cutoff,
                        Resume.processing_status != TaskStatus.DELETED.value,
                    ),
                    and_(
                        Resume.processing_status == TaskStatus.DELETED.value,
                        Resume.storage_key != "deleted",
                    ),
                )
            )
        ).all()
        for resume in expired:
            delete_resume_data(session, resume)
        return len(expired)


def _record_failure(task_id, resume_id, code: str, message: str, retry: bool) -> None:
    with SessionLocal() as session:
        task = session.get(ProcessingTask, task_id)
        task.error_code = code
        task.error_message_safe = message
        task.status = TaskStatus.RETRYING if retry else TaskStatus.FAILED
        if retry:
            delay = settings.task_retry_base_seconds * (
                2 ** max(task.attempt_count - 1, 0)
            )
            task.available_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
        else:
            task.completed_at = datetime.now(timezone.utc)
        session.get(Resume, resume_id).processing_status = task.status.value
        session.commit()


_stop_requested = False


def _handle_shutdown_signal(_signum, _frame) -> None:
    global _stop_requested
    _stop_requested = True
    logger.info("Resume worker shutdown signal received")


def run_worker(poll_seconds: float = 1.0, max_loops: int | None = None) -> None:
    global _stop_requested
    _stop_requested = False
    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _handle_shutdown_signal)
            except ValueError:
                pass
    logger.info("Resume worker started")
    next_retention_sweep = 0.0
    loops = 0
    try:
        while not _stop_requested:
            if max_loops is not None and loops >= max_loops:
                break
            loops += 1
            if time.monotonic() >= next_retention_sweep:
                expired_count = expire_retained_resumes()
                if expired_count:
                    logger.info(
                        "Retention sweep removed %s expired resumes", expired_count
                    )
                next_retention_sweep = time.monotonic() + 3600
            if not process_one() and not _stop_requested:
                time.sleep(poll_seconds)
    except KeyboardInterrupt:
        logger.info("Resume worker stopping")
    finally:
        engine.dispose()
        logger.info("Resume worker stopped")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_worker()

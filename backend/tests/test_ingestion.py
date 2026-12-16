from io import BytesIO
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

from docx import Document
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import routes
from app.core.config import settings
from app.db.base import Base
from app.ingestion.cleaner import clean_text
from app.ingestion.parser import DocumentParseError, parse_document
from app.main import app
from app.models.entities import Application, AuditEvent, Candidate, Job, MatchAnalysis, ProcessingBatch, ProcessingTask, RecruiterReview, Resume, ResumeExtraction, ReviewStatus, StructuredResume, TaskStatus, User
from app import worker
from app.ingestion.structurer import normalize_resume as real_normalize_resume


def pdf_bytes(text: str = "Experienced Python engineer with cloud architecture") -> bytes:
    buffer = BytesIO()
    doc = canvas.Canvas(buffer)
    doc.drawString(72, 720, text)
    doc.save()
    return buffer.getvalue()


def docx_bytes(text: str = "Python engineer — 数据平台") -> bytes:
    document = Document()
    document.add_paragraph(text)
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "SQL"
    table.cell(0, 1).text = "Experience"
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_parser_extracts_pdf_pages(tmp_path):
    path = tmp_path / "candidate.pdf"
    path.write_bytes(pdf_bytes())
    result = parse_document(path)
    assert result.document_type == "pdf"
    assert result.pages[0].page_number == 1
    assert "Python engineer" in result.text
    assert result.parser_version
    assert result.processing_duration_ms >= 0


def test_parser_extracts_docx_paragraphs_and_tables(tmp_path):
    path = tmp_path / "candidate.docx"
    path.write_bytes(docx_bytes())
    result = parse_document(path)
    assert result.document_type == "docx"
    assert "Python engineer" in result.text
    assert "数据平台" in result.text
    assert "SQL | Experience" in result.text


def test_parser_detects_empty_and_scanned_pdf(tmp_path):
    path = tmp_path / "scan.pdf"
    path.write_bytes(pdf_bytes(""))
    result = parse_document(path)
    assert result.status == "scanned_or_empty"
    assert "NO_EXTRACTABLE_TEXT" in result.warnings


def test_parser_reports_corrupt_pdf_without_content(tmp_path):
    path = tmp_path / "bad.pdf"
    path.write_bytes(b"%PDF-1.7 not really a pdf")
    try:
        parse_document(path)
    except DocumentParseError as exc:
        assert exc.code in {"CORRUPT_PDF", "INVALID_PDF"}
        assert "not really" not in str(exc)
    else:
        raise AssertionError("corrupt PDF should fail")


def test_cleaner_preserves_technical_punctuation():
    assert clean_text("C++\r\n\r\n\r\nNode.js\tAWS") == "C++\n\nNode.js AWS"


def test_upload_worker_retry_download_and_tenant_isolation(tmp_path, monkeypatch, caplog):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(worker, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "test-secret-token")
    monkeypatch.setattr(settings, "ingestion_user_id", str(uuid4()))
    monkeypatch.setattr(settings, "resume_storage_dir", str(tmp_path / "private"))
    monkeypatch.setattr(settings, "max_upload_bytes", 100_000)
    monkeypatch.setattr(settings, "max_upload_files", 4)
    monkeypatch.setattr(settings, "max_task_attempts", 3)
    actor_id = settings.ingestion_user_id
    client = TestClient(app)
    token = {"Authorization": "Bearer test-secret-token"}

    # Authentication rejects requests without an authorization credential.
    assert client.post("/api/v1/jobs", json={"title": "Data Engineer", "description": "Build systems", "created_by_id": str(uuid4())}).status_code == 401
    job_response = client.post("/api/v1/jobs", headers=token, json={"title": "Data Engineer", "description": "Build systems", "created_by_id": str(uuid4())})
    assert job_response.status_code == 201
    job_id = job_response.json()["id"]

    same_pdf = pdf_bytes()
    monkeypatch.setattr(settings, "max_upload_files", 1)
    too_many = client.post(f"/api/v1/jobs/{job_id}/resume-batches", headers=token, files=[
        ("files", ("one.pdf", same_pdf, "application/pdf")),
        ("files", ("two.pdf", same_pdf, "application/pdf")),
    ])
    assert too_many.status_code == 413
    monkeypatch.setattr(settings, "max_upload_files", 4)
    upload = client.post(f"/api/v1/jobs/{job_id}/resume-batches", headers=token, files=[
        ("files", ("good.pdf", same_pdf, "text/plain")),
        ("files", ("copy.pdf", same_pdf, "application/x-evil")),
        ("files", ("unsupported.txt", b"hello", "application/pdf")),
    ])
    # Signature/extension checks reject the entire batch and do not commit partial task records.
    assert upload.status_code == 415
    upload = client.post(f"/api/v1/jobs/{job_id}/resume-batches", headers=token, files=[
        ("files", ("good.pdf", same_pdf, "text/plain")),
        ("files", ("copy.pdf", same_pdf, "application/x-evil")),
    ])
    assert upload.status_code == 202, upload.text
    payload = upload.json()
    assert len(payload["tasks"]) == 2
    assert payload["tasks"][1]["duplicate_of_resume_id"] == payload["tasks"][0]["resume_id"]

    assert worker.process_one() is True
    assert worker.process_one() is True
    assert worker.process_one() is False
    batch = client.get(f"/api/v1/batches/{payload['batch_id']}", headers=token).json()
    assert batch["counts"]["completed"] == 2
    extraction = client.get(f"/api/v1/resumes/{payload['tasks'][0]['resume_id']}/extraction", headers=token)
    assert extraction.status_code == 200
    assert "Python engineer" in extraction.json()["cleaned_text"]
    download = client.get(f"/api/v1/resumes/{payload['tasks'][0]['resume_id']}/download", headers=token)
    assert download.status_code == 200 and download.content.startswith(b"%PDF-")

    # A malformed but correctly signed PDF fails as a processing error and can be retried safely.
    malformed = client.post(f"/api/v1/jobs/{job_id}/resume-batches", headers=token, files={"files": ("broken.pdf", b"%PDF-1.7 broken", "application/pdf")}).json()
    broken_task = malformed["tasks"][0]["task_id"]
    assert worker.process_one() is True
    task_list = client.get(f"/api/v1/batches/{malformed['batch_id']}/tasks", headers=token).json()
    assert task_list["tasks"][0]["status"] == "failed"
    assert task_list["tasks"][0]["error_code"] in {"CORRUPT_PDF", "INVALID_PDF"}
    assert "stage=parse_document" in " ".join(
        record.getMessage() for record in caplog.records
    )
    retry = client.post(f"/api/v1/tasks/{broken_task}/retry", headers=token)
    assert retry.status_code == 202 and retry.json()["status"] == "queued"
    assert worker.process_one() is True
    session = factory()
    try:
        failed_task = session.get(ProcessingTask, UUID(broken_task))
        assert failed_task.status == TaskStatus.FAILED
        assert failed_task.attempt_count == 2
    finally:
        session.close()
    assert client.post(f"/api/v1/tasks/{broken_task}/retry", headers=token).status_code == 202
    assert worker.process_one() is True
    assert client.post(f"/api/v1/tasks/{broken_task}/retry", headers=token).status_code == 409

    # A different job owner cannot read this batch or resume.
    other_id = uuid4()
    with factory.begin() as session:
        session.add(User(id=other_id, email="other@example.invalid", display_name="Other"))
        other_job = Job(title="Other", description="Other", created_by_id=other_id)
        session.add(other_job)
        session.flush()
        assert session.get(Job, other_job.id).created_by_id != UUID(settings.ingestion_user_id)
    monkeypatch.setattr(settings, "ingestion_user_id", str(other_id))
    assert client.get(f"/api/v1/batches/{payload['batch_id']}", headers=token).status_code == 404
    assert client.get(f"/api/v1/resumes/{payload['tasks'][0]['resume_id']}/download", headers=token).status_code == 404
    monkeypatch.setattr(settings, "ingestion_user_id", actor_id)
    deleted_id = payload["tasks"][0]["resume_id"]
    assert client.delete(f"/api/v1/resumes/{deleted_id}", headers=token).status_code == 204
    assert client.get(f"/api/v1/resumes/{deleted_id}/download", headers=token).status_code == 404
    with factory() as session:
        assert session.get(Resume, UUID(deleted_id)).processing_status == "deleted"
        assert session.scalar(select(Application).where(Application.job_id == UUID(job_id))) is not None
    engine.dispose()


def test_worker_key_error_logs_safe_stage_trace_and_fails_without_retry(
    tmp_path, monkeypatch, caplog
):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(worker, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "test-secret-token")
    monkeypatch.setattr(settings, "ingestion_user_id", str(uuid4()))
    monkeypatch.setattr(settings, "resume_storage_dir", str(tmp_path / "private"))
    monkeypatch.setattr(settings, "max_task_attempts", 3)
    client = TestClient(app)
    token = {"Authorization": "Bearer test-secret-token"}
    job = client.post(
        "/api/v1/jobs",
        headers=token,
        json={"title": "Test", "description": "Test", "created_by_id": str(uuid4())},
    ).json()
    batch = client.post(
        f"/api/v1/jobs/{job['id']}/resume-batches",
        headers=token,
        files={"files": ("private-candidate-name.pdf", pdf_bytes(), "application/pdf")},
    ).json()

    def broken_normalizer(*args, **kwargs):
        raise KeyError("projects")

    monkeypatch.setattr(worker, "normalize_resume", broken_normalizer)
    assert worker.process_one() is True
    task_id = UUID(batch["tasks"][0]["task_id"])
    with factory() as session:
        task = session.get(ProcessingTask, task_id)
        assert task.status == TaskStatus.FAILED
        assert task.attempt_count == 1
        assert task.error_code == "CDM_SCHEMA_ERROR"

    message = " ".join(record.getMessage() for record in caplog.records)
    assert "stage=normalize_resume" in message
    assert "error_type=KeyError" in message
    assert "Missing expected field: projects" in message
    assert "worker.py:" in message
    assert "attempt=1" in message and "final_status=failed" in message
    assert "private-candidate-name" not in message
    assert "Python engineer" not in message
    engine.dispose()


def test_failed_task_category_recovery_checks_storage_and_is_idempotent(
    tmp_path, monkeypatch
):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(worker, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "recovery-test-token")
    monkeypatch.setattr(settings, "ingestion_user_id", str(uuid4()))
    monkeypatch.setattr(settings, "resume_storage_dir", str(tmp_path / "private"))
    monkeypatch.setattr(settings, "max_task_attempts", 3)
    client = TestClient(app)
    headers = {"Authorization": "Bearer recovery-test-token"}
    job = client.post(
        "/api/v1/jobs",
        headers=headers,
        json={"title": "Test", "description": "Test", "created_by_id": str(uuid4())},
    ).json()
    batch = client.post(
        f"/api/v1/jobs/{job['id']}/resume-batches",
        headers=headers,
        files={"files": ("synthetic.pdf", pdf_bytes(), "application/pdf")},
    ).json()
    task_id = UUID(batch["tasks"][0]["task_id"])

    def broken_normalizer(*args, **kwargs):
        raise KeyError("projects")

    monkeypatch.setattr(worker, "normalize_resume", broken_normalizer)
    assert worker.process_one() is True
    with factory.begin() as session:
        task = session.get(ProcessingTask, task_id)
        task.attempt_count = 3  # Simulate a pre-fix task that exhausted retries.

    monkeypatch.setattr(worker, "normalize_resume", real_normalize_resume)
    queued = client.post(
        f"/api/v1/batches/{batch['batch_id']}/retry-failed",
        headers=headers,
        json={"error_code": "CDM_SCHEMA_ERROR", "limit": 25},
    )
    assert queued.status_code == 202, queued.text
    assert queued.json()["queued_count"] == 1
    assert queued.json()["task_ids"] == [str(task_id)]
    assert worker.process_one() is True

    with factory() as session:
        task = session.get(ProcessingTask, task_id)
        assert task.status == TaskStatus.COMPLETED
        assert task.attempt_count == 1
        assert session.scalar(
            select(func.count(ResumeExtraction.id)).where(
                ResumeExtraction.resume_id == task.resume_id
            )
        ) == 1
        assert session.scalar(
            select(func.count(StructuredResume.id)).where(
                StructuredResume.resume_id == task.resume_id
            )
        ) == 1
        assert session.scalar(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.action == "failed_task_requeued"
            )
        ) == 1

    no_more_failed = client.post(
        f"/api/v1/batches/{batch['batch_id']}/retry-failed",
        headers=headers,
        json={"error_code": "CDM_SCHEMA_ERROR", "limit": 25},
    )
    assert no_more_failed.status_code == 202
    assert no_more_failed.json()["queued_count"] == 0

    unavailable_batch = client.post(
        f"/api/v1/jobs/{job['id']}/resume-batches",
        headers=headers,
        files={"files": ("unavailable.pdf", pdf_bytes(), "application/pdf")},
    ).json()
    unavailable_task_id = UUID(unavailable_batch["tasks"][0]["task_id"])
    monkeypatch.setattr(worker, "normalize_resume", broken_normalizer)
    assert worker.process_one() is True
    monkeypatch.setattr(worker, "normalize_resume", real_normalize_resume)
    with factory() as session:
        unavailable_task = session.get(ProcessingTask, unavailable_task_id)
        stored_file = Path(settings.resume_storage_dir) / session.get(
            Resume, unavailable_task.resume_id
        ).storage_key
    stored_file.unlink()
    missing_source = client.post(
        f"/api/v1/batches/{unavailable_batch['batch_id']}/retry-failed",
        headers=headers,
        json={"task_ids": [str(unavailable_task_id)]},
    )
    assert missing_source.status_code == 409
    assert missing_source.json()["detail"]["code"] == "SOURCE_DOCUMENT_MISSING"
    with factory() as session:
        assert session.get(ProcessingTask, unavailable_task_id).status == TaskStatus.FAILED
    engine.dispose()


def test_worker_failure_policy_separates_permanent_and_transient_errors():
    assert worker._failure_policy(KeyError("field"), 1) == (
        "CDM_SCHEMA_ERROR",
        False,
    )
    assert worker._failure_policy(FileNotFoundError(), 1) == (
        "STORAGE_OBJECT_MISSING",
        False,
    )
    assert worker._failure_policy(TimeoutError(), 1) == (
        "TRANSIENT_PROCESSING_ERROR",
        True,
    )
    assert worker._failure_policy(TimeoutError(), settings.max_task_attempts) == (
        "TRANSIENT_PROCESSING_ERROR",
        False,
    )


def test_batch_delete_selected_failed_resume_data_is_audited_and_scoped(
    tmp_path, monkeypatch
):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "test-secret-token")
    monkeypatch.setattr(settings, "ingestion_user_id", str(uuid4()))
    monkeypatch.setattr(settings, "resume_storage_dir", str(tmp_path / "private"))
    client = TestClient(app)
    headers = {"Authorization": "Bearer test-secret-token"}
    job = client.post(
        "/api/v1/jobs",
        headers=headers,
        json={"title": "Data Analyst", "description": "Analyze systems"},
    ).json()
    batch = client.post(
        f"/api/v1/jobs/{job['id']}/resume-batches",
        headers=headers,
        files={"files": ("test.pdf", pdf_bytes(), "application/pdf")},
    ).json()
    task_id = UUID(batch["tasks"][0]["task_id"])
    resume_id = UUID(batch["tasks"][0]["resume_id"])
    with factory.begin() as session:
        task = session.get(ProcessingTask, task_id)
        task.status = TaskStatus.FAILED
        task.error_code = "CDM_SCHEMA_ERROR"
        resume = session.get(Resume, resume_id)
        resume.processing_status = TaskStatus.FAILED.value
        resume.content_sha256 = "a" * 64
        stored_file = Path(settings.resume_storage_dir) / resume.storage_key

    response = client.post(
        f"/api/v1/batches/{batch['batch_id']}/delete-failed-data",
        headers=headers,
        json={"task_ids": [str(task_id)]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["deleted_count"] == 1
    assert response.json()["retained"] == "application and recruiter review history"
    assert not stored_file.exists()
    with factory() as session:
        resume = session.get(Resume, resume_id)
        task = session.get(ProcessingTask, task_id)
        assert resume.processing_status == TaskStatus.DELETED.value
        assert resume.storage_key == "deleted"
        assert resume.content_sha256 == ""
        assert task.status == TaskStatus.DELETED
        assert task.error_code == "RESUME_DELETED"
        assert session.scalar(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.actor_id == UUID(settings.ingestion_user_id),
                AuditEvent.action == "failed_resume_content_deleted",
            )
        ) == 1
        assert session.scalar(
            select(func.count(Application.id)).where(Application.job_id == UUID(job["id"]))
        ) == 1

    not_failed = client.post(
        f"/api/v1/batches/{batch['batch_id']}/delete-failed-data",
        headers=headers,
        json={"task_ids": [str(task_id)]},
    )
    assert not_failed.status_code == 404
    engine.dispose()


def test_invalid_signature_large_file_and_retry_limit(tmp_path, monkeypatch):
    # Signature validation happens before any database rows are made.
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "test-secret-token")
    monkeypatch.setattr(settings, "ingestion_user_id", str(uuid4()))
    monkeypatch.setattr(settings, "resume_storage_dir", str(tmp_path / "private"))
    monkeypatch.setattr(settings, "max_upload_bytes", 24)
    client = TestClient(app)
    token = {"Authorization": "Bearer test-secret-token"}
    job = client.post("/api/v1/jobs", headers=token, json={"title": "Test", "description": "Test", "created_by_id": str(uuid4())}).json()
    invalid = client.post(f"/api/v1/jobs/{job['id']}/resume-batches", headers=token, files={"files": ("fake.pdf", b"plain text", "application/pdf")})
    assert invalid.status_code == 415
    large = client.post(f"/api/v1/jobs/{job['id']}/resume-batches", headers=token, files={"files": ("large.pdf", pdf_bytes(), "application/pdf")})
    assert large.status_code == 413
    assert client.get(f"/api/v1/resumes/{uuid4()}/download", headers=token).status_code == 404
    engine.dispose()


def test_retention_sweep_deletes_resume_content_and_preserves_review_records(tmp_path, monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(worker, "SessionLocal", factory)
    monkeypatch.setattr(settings, "resume_storage_dir", str(tmp_path / "private"))
    monkeypatch.setattr(settings, "resume_retention_days", 1)
    stored_path = Path(settings.resume_storage_dir) / "expired.pdf"
    stored_path.parent.mkdir(parents=True)
    stored_path.write_bytes(pdf_bytes())
    user_id, job_id, candidate_id = uuid4(), uuid4(), uuid4()
    resume_id, batch_id = uuid4(), uuid4()
    application_id = uuid4()
    extraction_id = uuid4()
    with factory.begin() as session:
        session.add(User(id=user_id, email="reviewer@example.invalid", display_name="Reviewer"))
        session.add(Job(id=job_id, title="Test", description="Test", created_by_id=user_id))
        session.add(Candidate(id=candidate_id))
        session.add(ProcessingBatch(id=batch_id, job_id=job_id, created_by_id=user_id, total_files=1))
        session.add(Application(id=application_id, job_id=job_id, candidate_id=candidate_id, review_status=ReviewStatus.SHORTLISTED))
        session.add(Resume(id=resume_id, candidate_id=candidate_id, storage_key="expired.pdf", content_sha256="a" * 64, media_type="application/pdf", uploaded_at=datetime.now(timezone.utc) - timedelta(days=2)))
        session.add(ProcessingTask(batch_id=batch_id, resume_id=resume_id, status=TaskStatus.COMPLETED))
        session.add(ResumeExtraction(id=extraction_id, resume_id=resume_id, extracted_text="sensitive text", cleaned_text="sensitive text", page_data=[], parser_version="1", cleaning_version="1", extraction_status="completed", warnings=[]))
        session.add(MatchAnalysis(run_id=uuid4(), application_id=application_id, resume_id=resume_id, extraction_id=extraction_id, analysis_status="complete", algorithm_version="tfidf-cosine-v1", feature_version="v1", sklearn_version="1.6.1", matched_requirements=[], unresolved_requirements=[], skill_evidence={}, warnings=[], interpretation="mention-only", input_fingerprint="c" * 64, vectorizer_config={}))
        session.add(RecruiterReview(application_id=application_id, reviewer_id=user_id, notes="Retain review history"))
    assert worker.expire_retained_resumes() == 1
    assert not stored_path.exists()
    with factory() as session:
        assert session.get(Resume, resume_id).processing_status == "deleted"
        assert session.scalar(select(ResumeExtraction).where(ResumeExtraction.resume_id == resume_id)) is None
        assert session.scalar(select(MatchAnalysis).where(MatchAnalysis.resume_id == resume_id)) is None
        assert session.scalar(select(Application).where(Application.candidate_id == candidate_id)).review_status == ReviewStatus.SHORTLISTED
        task_id = session.scalar(select(ProcessingTask.id).where(ProcessingTask.resume_id == resume_id))
        assert session.get(ProcessingTask, task_id).status == TaskStatus.DELETED
        review = session.scalar(select(RecruiterReview).where(RecruiterReview.application_id == application_id))
        assert review.notes == "Retain review history"
    engine.dispose()

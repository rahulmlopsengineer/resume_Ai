from datetime import datetime, timedelta, timezone
from io import BytesIO
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import worker
from app.api.routes import safe_original_filename
from app.core.config import Settings, settings
from app.db.base import Base
from app.ingestion import storage
from app.ingestion.storage import (
    delete_object,
    local_processing_path,
    new_storage_key,
    object_exists,
    put_file,
    storage_path,
    stream_object,
)
from app.main import app
from app.models.entities import (
    Candidate,
    Job,
    ProcessingBatch,
    ProcessingTask,
    Resume,
    ResumeExtraction,
    TaskStatus,
    User,
)


def test_production_configuration_rejects_unsafe_defaults():
    with pytest.raises(ValidationError, match="PostgreSQL"):
        Settings(
            _env_file=None,
            app_env="production",
            ingestion_api_token="x" * 40,
            database_url="sqlite:///resumeai.db",
            frontend_url="https://resume.example",
        )
    with pytest.raises(ValidationError, match="32 characters"):
        Settings(
            _env_file=None,
            app_env="production",
            ingestion_api_token="short",
            database_url="postgresql+psycopg://user:pass@localhost/db",
            frontend_url="https://resume.example",
        )
    with pytest.raises(ValidationError, match="HTTPS"):
        Settings(
            _env_file=None,
            app_env="production",
            ingestion_api_token="x" * 40,
            database_url="postgresql+psycopg://user:pass@localhost/db",
            frontend_url="http://resume.example",
        )
    with pytest.raises(ValidationError, match="AI_CREDENTIALS_SECRET"):
        Settings(
            _env_file=None,
            app_env="production",
            ingestion_api_token="x" * 40,
            auth_signing_secret="y" * 40,
            database_url="postgresql+psycopg://user:pass@localhost/db",
            frontend_url="https://resume.example",
            ai_credentials_secret="replace-with-a-random-32-character-secret",
        )


def test_local_private_storage_round_trip_and_path_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "resume_storage_dir", str(tmp_path / "private"))
    monkeypatch.setattr(settings, "storage_provider", "local")
    source = tmp_path / "source.pdf"
    source.write_bytes(b"synthetic file")
    key = new_storage_key(".pdf")
    put_file(source, key)
    stored = storage_path(key)
    assert object_exists(key)
    assert stored.read_bytes() == source.read_bytes()
    if os.name != "nt":
        assert stored.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError):
        storage_path("../outside.pdf")
    delete_object(key)
    assert not object_exists(key)


def test_s3_storage_adapter_uses_private_bucket_operations(tmp_path, monkeypatch):
    class StubS3:
        objects = {}

        def upload_file(self, source, bucket, key, ExtraArgs):
            assert bucket == "synthetic-private-bucket"
            assert ExtraArgs == {"ServerSideEncryption": "AES256"}
            self.objects[key] = Path(source).read_bytes()

        def download_file(self, bucket, key, destination):
            assert bucket == "synthetic-private-bucket"
            Path(destination).write_bytes(self.objects[key])

        def head_object(self, Bucket, Key):
            if Key not in self.objects:
                raise FileNotFoundError(Key)
            return {}

        def get_object(self, Bucket, Key):
            return {"Body": BytesIO(self.objects[Key])}

        def delete_object(self, Bucket, Key):
            self.objects.pop(Key, None)

        def head_bucket(self, Bucket):
            assert Bucket == "synthetic-private-bucket"

    client = StubS3()
    monkeypatch.setattr(settings, "storage_provider", "s3")
    monkeypatch.setattr(settings, "storage_bucket", "synthetic-private-bucket")
    monkeypatch.setattr(settings, "storage_endpoint_url", "")
    monkeypatch.setattr(storage, "_s3_client", lambda: client)
    source = tmp_path / "synthetic.pdf"
    source.write_bytes(b"synthetic private S3 payload")
    key = new_storage_key(".pdf")
    put_file(source, key)
    assert object_exists(key)
    with local_processing_path(key) as local_copy:
        assert local_copy.read_bytes() == source.read_bytes()
    assert b"".join(stream_object(key)) == source.read_bytes()
    assert storage.storage_healthcheck()
    delete_object(key)
    assert not object_exists(key)


def test_upload_filename_sanitizes_windows_paths_and_control_characters():
    assert safe_original_filename(r"C:\Users\candidate\resume.pdf") == "resume.pdf"
    assert safe_original_filename("re\r\nsume.pdf") == "resume.pdf"
    assert safe_original_filename("../../resume.docx") == "resume.docx"


def test_health_readiness_request_ids_and_security_headers(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    monkeypatch.setattr("app.main.engine", engine)
    monkeypatch.setattr("app.main.storage_healthcheck", lambda: True)
    client = TestClient(app)
    live = client.get("/health")
    ready = client.get("/ready", headers={"X-Request-ID": "review-ready-1"})
    assert live.status_code == 200 and live.json() == {"status": "ok"}
    assert ready.status_code == 200 and ready.json()["database"] == "ok"
    assert ready.headers["x-request-id"] == "review-ready-1"
    assert ready.headers["x-content-type-options"] == "nosniff"
    assert ready.headers["x-frame-options"] == "DENY"
    engine.dispose()


def test_rate_limit_returns_safe_429(monkeypatch):
    from app import main

    main._rate_windows.pop("testclient", None)


def test_cors_preflight_does_not_consume_rate_limit(monkeypatch):
    from app import main

    main._rate_windows.pop("testclient", None)
    monkeypatch.setattr(settings, "rate_limit_per_minute", 1)
    client = TestClient(app)
    preflight = client.options(
        "/api/v1/ocr/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert preflight.status_code == 200
    assert client.get("/health").status_code == 200
    assert client.get("/health").status_code == 429
    main._rate_windows.pop("testclient", None)
    monkeypatch.setattr(settings, "rate_limit_per_minute", 1)
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    response = client.get("/health")
    assert response.status_code == 429
    assert response.json()["detail"]["code"] == "RATE_LIMITED"
    main._rate_windows.pop("testclient", None)


def test_worker_recovers_exhausted_stale_task(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(worker, "SessionLocal", factory)
    monkeypatch.setattr(settings, "worker_task_timeout_seconds", 1)
    now = datetime.now(timezone.utc)
    with factory() as session:
        user = User(email="worker-test@local.invalid", display_name="Test")
        session.add(user)
        session.flush()
        job = Job(title="Synthetic", description="test", created_by_id=user.id)
        candidate = Candidate()
        session.add_all([job, candidate])
        session.flush()
        batch = ProcessingBatch(job_id=job.id, created_by_id=user.id, total_files=1)
        resume = Resume(
            candidate_id=candidate.id,
            storage_key="synthetic.pdf",
            content_sha256="a" * 64,
            media_type="application/pdf",
            original_filename="synthetic.pdf",
            processing_status="processing",
        )
        session.add_all([batch, resume])
        session.flush()
        task = ProcessingTask(
            batch_id=batch.id,
            resume_id=resume.id,
            status=TaskStatus.PROCESSING,
            attempt_count=3,
            started_at=now - timedelta(minutes=2),
            available_at=now,
        )
        session.add(task)
        session.commit()
        task_id = task.id
    assert worker.process_one() is False
    with factory() as session:
        task = session.get(ProcessingTask, task_id)
        assert task.status == TaskStatus.FAILED
        assert task.error_code == "WORKER_LEASE_EXPIRED"
    engine.dispose()


def test_failed_object_delete_hides_resume_and_is_retried(tmp_path, monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(worker, "SessionLocal", factory)
    monkeypatch.setattr(settings, "resume_retention_days", 365)
    deleted_keys = []

    def failed_delete(key):
        raise OSError("synthetic storage outage")

    monkeypatch.setattr(worker, "delete_object", failed_delete)
    with factory() as session:
        candidate = Candidate()
        session.add(candidate)
        session.flush()
        resume = Resume(
            candidate_id=candidate.id,
            storage_key="synthetic-pending-delete.pdf",
            content_sha256="b" * 64,
            media_type="application/pdf",
            original_filename="synthetic.pdf",
            processing_status="completed",
        )
        session.add(resume)
        session.flush()
        session.add(
            ResumeExtraction(
                resume_id=resume.id,
                extracted_text="synthetic private text",
                cleaned_text="synthetic private text",
                page_data=[],
                parser_version="test",
                cleaning_version="test",
                extraction_status="completed",
                warnings=[],
                processing_duration_ms=0,
            )
        )
        session.commit()
        resume_id = resume.id
        worker.delete_resume_data(session, resume)
        assert (
            session.get(Resume, resume_id).processing_status == TaskStatus.DELETED.value
        )
        assert (
            session.get(Resume, resume_id).storage_key == "synthetic-pending-delete.pdf"
        )
        assert session.get(Resume, resume_id).extraction is None

    def successful_delete(key):
        deleted_keys.append(key)

    monkeypatch.setattr(worker, "delete_object", successful_delete)
    assert worker.expire_retained_resumes() == 1
    with factory() as session:
        assert session.get(Resume, resume_id).storage_key == "deleted"
    assert deleted_keys == ["synthetic-pending-delete.pdf"]
    engine.dispose()

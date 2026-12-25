from __future__ import annotations

from io import BytesIO
from pathlib import Path
import sys
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import worker
from app.api import routes
from app.core.config import Settings, settings
from app.db.base import Base, database_connect_args, normalize_database_url
from app.ingestion import storage
from app.main import app
from app.models.entities import ProcessingTask, Resume, TaskStatus


def _make_pdf_bytes(text: str) -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 740, text)
    c.save()
    return buf.getvalue()


class _StubS3:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.fail_put = False
        self.fail_head_bucket = False

    def upload_file(self, source, bucket, key, ExtraArgs):
        assert bucket == "staging-private-bucket"
        assert ExtraArgs == {"ServerSideEncryption": "AES256"}
        if self.fail_put:
            raise ConnectionError("S3 endpoint unreachable")
        self.objects[key] = Path(source).read_bytes()

    def download_file(self, bucket, key, destination):
        assert bucket == "staging-private-bucket"
        if key not in self.objects:
            raise FileNotFoundError(key)
        Path(destination).write_bytes(self.objects[key])

    def head_object(self, Bucket, Key):
        assert Bucket == "staging-private-bucket"
        if Key not in self.objects:
            raise FileNotFoundError(Key)
        return {}

    def get_object(self, Bucket, Key):
        assert Bucket == "staging-private-bucket"
        if Key not in self.objects:
            raise FileNotFoundError(Key)
        return {"Body": BytesIO(self.objects[Key])}

    def delete_object(self, Bucket, Key):
        assert Bucket == "staging-private-bucket"
        self.objects.pop(Key, None)

    def head_bucket(self, Bucket):
        if self.fail_head_bucket:
            raise ConnectionError("S3 bucket unreachable")
        assert Bucket == "staging-private-bucket"


def test_neon_database_url_normalization_and_pooler_args():
    pooled = normalize_database_url(
        "postgres://user:pass@ep-cool-bird-12345-pooler.us-east-2.aws.neon.tech/neondb?sslmode=require"
    )
    assert pooled.startswith("postgresql+psycopg://")
    assert "sslmode=require" in pooled
    assert database_connect_args(pooled) == {"prepare_threshold": None}

    direct = normalize_database_url(
        "postgresql://user:pass@ep-cool-bird-12345.us-east-2.aws.neon.tech/neondb?sslmode=require"
    )
    assert direct.startswith("postgresql+psycopg://")
    assert database_connect_args(direct) == {}

    assert database_connect_args("sqlite:///./resumeai.db") == {"check_same_thread": False}


def test_production_settings_require_auth_signing_secret():
    with pytest.raises(ValidationError, match="AUTH_SIGNING_SECRET"):
        Settings(
            _env_file=None,
            app_env="production",
            auth_mode="multi_user",
            ingestion_api_token="x" * 40,
            ai_credentials_secret="y" * 40,
            database_url="postgresql+psycopg://user:pass@db.example/resumeai?sslmode=require",
            frontend_url="https://staging.vercel.app",
        )


def test_private_s3_upload_worker_download_delete_cross_user_and_failures(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(worker, "SessionLocal", factory)
    monkeypatch.setattr("app.main.engine", engine)

    stub_s3 = _StubS3()
    monkeypatch.setattr(settings, "storage_provider", "s3")
    monkeypatch.setattr(settings, "storage_bucket", "staging-private-bucket")
    monkeypatch.setattr(settings, "storage_region", "us-east-2")
    monkeypatch.setattr(settings, "storage_endpoint_url", "")
    monkeypatch.setattr(settings, "auth_signing_secret", "staging-auth-signing-secret-32-chars")
    monkeypatch.setattr(storage, "_s3_client", lambda: stub_s3)

    client = TestClient(app)

    alice_token = client.post(
        "/api/v1/auth/register",
        json={"email": "s3-alice@example.com", "password": "StrongPassword123!", "display_name": "Alice"},
    ).json()["access_token"]
    bob_token = client.post(
        "/api/v1/auth/register",
        json={"email": "s3-bob@example.com", "password": "StrongPassword456!", "display_name": "Bob"},
    ).json()["access_token"]
    alice_headers = {"Authorization": f"Bearer {alice_token}"}
    bob_headers = {"Authorization": f"Bearer {bob_token}"}

    # Readiness succeeds when S3 bucket & DB are reachable; fails 503 on S3 failure without leaking secrets
    assert client.get("/ready").status_code == 200
    stub_s3.fail_head_bucket = True
    bad_ready = client.get("/ready")
    assert bad_ready.status_code == 503
    assert bad_ready.json()["storage"] in {"unknown", "unavailable"}
    assert "pass" not in bad_ready.text.lower()
    stub_s3.fail_head_bucket = False

    job = client.post(
        "/api/v1/jobs",
        headers=alice_headers,
        json={
            "title": "Staging Data Engineer",
            "description": "Python and SQL pipelines.",
            "requirements": [{"text": "Python", "kind": "required", "importance": 1}],
        },
    ).json()

    pdf_bytes = _make_pdf_bytes("SYNTHETIC TEST RESUME - Skills: Python and PostgreSQL.")

    # Storage connection failure during upload must return 500 without leaking secrets or leaving orphan Resume/Task rows
    stub_s3.fail_put = True
    failed_upload = client.post(
        f"/api/v1/jobs/{job['id']}/resume-batches",
        headers=alice_headers,
        files=[("files", ("synthetic.pdf", pdf_bytes, "application/pdf"))],
    )
    assert failed_upload.status_code == 500
    assert "pass" not in failed_upload.text.lower()
    with factory() as session:
        assert session.scalars(select(Resume)).all() == []
        assert session.scalars(select(ProcessingTask)).all() == []
    stub_s3.fail_put = False

    # Successful upload -> worker processes S3 object -> owner download -> cross-user denial
    upload = client.post(
        f"/api/v1/jobs/{job['id']}/resume-batches",
        headers=alice_headers,
        files=[("files", ("synthetic.pdf", pdf_bytes, "application/pdf"))],
    )
    assert upload.status_code == 202, upload.text
    resume_id = upload.json()["tasks"][0]["resume_id"]
    assert len(stub_s3.objects) == 1

    # Run representative worker task from queued -> completed
    assert worker.process_one() is True
    with factory() as session:
        res_row = session.get(Resume, UUID(resume_id))
        assert res_row is not None
        assert res_row.processing_status == TaskStatus.COMPLETED.value

    # Cross-user denial
    assert client.get(f"/api/v1/resumes/{resume_id}/download", headers=bob_headers).status_code == 404
    assert client.delete(f"/api/v1/resumes/{resume_id}", headers=bob_headers).status_code == 404

    # Owner download works
    dl = client.get(f"/api/v1/resumes/{resume_id}/download", headers=alice_headers)
    assert dl.status_code == 200
    assert dl.content == pdf_bytes
    assert dl.headers["cache-control"] == "no-store"

    # Missing object returns 404 RESUME_FILE_NOT_FOUND
    saved_key = next(iter(stub_s3.objects.keys()))
    saved_payload = stub_s3.objects.pop(saved_key)
    missing = client.get(f"/api/v1/resumes/{resume_id}/download", headers=alice_headers)
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "RESUME_FILE_NOT_FOUND"
    stub_s3.objects[saved_key] = saved_payload

    # Owner deletion wipes DB extracted content & removes S3 object
    deleted = client.delete(f"/api/v1/resumes/{resume_id}", headers=alice_headers)
    assert deleted.status_code == 204
    assert stub_s3.objects == {}
    engine.dispose()


def test_worker_run_loops_exits_cleanly(monkeypatch):
    disposed = {"called": False}

    class _DummyEngine:
        def dispose(self):
            disposed["called"] = True

    monkeypatch.setattr(worker, "engine", _DummyEngine())
    monkeypatch.setattr(worker, "process_one", lambda: False)
    monkeypatch.setattr(worker, "expire_retained_resumes", lambda: 0)
    monkeypatch.setattr(worker.time, "sleep", lambda _seconds: None)
    worker.run_worker(poll_seconds=0.01, max_loops=1)
    assert disposed["called"] is True


def test_s3_and_r2_request_parameters_and_endpoint_detection(tmp_path, monkeypatch):
    assert storage._is_cloudflare_r2_endpoint("") is False
    assert storage._is_cloudflare_r2_endpoint("https://s3.us-east-2.amazonaws.com") is False
    assert (
        storage._is_cloudflare_r2_endpoint(
            "https://r2.cloudflarestorage.com.attacker.invalid"
        )
        is False
    )
    assert (
        storage._is_cloudflare_r2_endpoint("https://acct123.r2.cloudflarestorage.com")
        is True
    )
    assert (
        storage._is_cloudflare_r2_endpoint(
            "https://acct123.eu.r2.cloudflarestorage.com/"
        )
        is True
    )

    recorded_clients: list[tuple[str, dict[str, object]]] = []
    recorded_uploads: list[tuple[tuple[object, ...], dict[str, object]]] = []

    class _FakeBoto3Client:
        def upload_file(self, *args, **kwargs):
            recorded_uploads.append((args, kwargs))

    def _fake_boto3_client(service_name, **kwargs):
        recorded_clients.append((service_name, kwargs))
        return _FakeBoto3Client()

    monkeypatch.setitem(sys.modules, "boto3", SimpleNamespace(client=_fake_boto3_client))
    src = tmp_path / "sample.pdf"
    src.write_bytes(b"%PDF-1.4\n%synthetic\n")

    # AWS S3: no custom endpoint, sends ServerSideEncryption=AES256
    monkeypatch.setattr(settings, "storage_provider", "s3")
    monkeypatch.setattr(settings, "storage_bucket", "aws-private-bucket")
    monkeypatch.setattr(settings, "storage_region", "us-east-2")
    monkeypatch.setattr(settings, "storage_endpoint_url", "")
    monkeypatch.setattr(settings, "storage_access_key", "aws-ak")
    monkeypatch.setattr(settings, "storage_secret_key", "aws-sk")
    assert storage._s3_upload_extra_args() == {"ServerSideEncryption": "AES256"}
    storage.put_file(src, "aws-key.pdf")

    # Cloudflare R2: custom .r2.cloudflarestorage.com endpoint, omits ServerSideEncryption
    monkeypatch.setattr(settings, "storage_bucket", "r2-private-bucket")
    monkeypatch.setattr(settings, "storage_region", "auto")
    monkeypatch.setattr(
        settings,
        "storage_endpoint_url",
        "https://acct123.r2.cloudflarestorage.com",
    )
    monkeypatch.setattr(settings, "storage_access_key", "r2-ak")
    monkeypatch.setattr(settings, "storage_secret_key", "r2-sk")
    assert storage._s3_upload_extra_args() is None
    storage.put_file(src, "r2-key.pdf")

    assert recorded_clients == [
        (
            "s3",
            {
                "region_name": "us-east-2",
                "endpoint_url": None,
                "aws_access_key_id": "aws-ak",
                "aws_secret_access_key": "aws-sk",
            },
        ),
        (
            "s3",
            {
                "region_name": "auto",
                "endpoint_url": "https://acct123.r2.cloudflarestorage.com",
                "aws_access_key_id": "r2-ak",
                "aws_secret_access_key": "r2-sk",
            },
        ),
    ]
    assert recorded_uploads[0][0][1:] == ("aws-private-bucket", "aws-key.pdf")
    assert recorded_uploads[0][1] == {"ExtraArgs": {"ServerSideEncryption": "AES256"}}
    assert recorded_uploads[1][0][1:] == ("r2-private-bucket", "r2-key.pdf")
    assert "ExtraArgs" not in recorded_uploads[1][1]


def test_r2_compatible_upload_download_delete_and_healthcheck(monkeypatch):
    class _StubR2:
        def __init__(self) -> None:
            self.objects: dict[str, bytes] = {}
            self.fail_head_bucket = False

        def upload_file(self, source, bucket, key, **kwargs):
            assert bucket == "r2-staging-bucket"
            extra = kwargs.get("ExtraArgs") or {}
            assert "ServerSideEncryption" not in extra
            self.objects[key] = Path(source).read_bytes()

        def download_file(self, bucket, key, destination):
            assert bucket == "r2-staging-bucket"
            if key not in self.objects:
                raise FileNotFoundError(key)
            Path(destination).write_bytes(self.objects[key])

        def head_object(self, Bucket, Key):
            assert Bucket == "r2-staging-bucket"
            if Key not in self.objects:
                raise FileNotFoundError(Key)
            return {}

        def get_object(self, Bucket, Key):
            assert Bucket == "r2-staging-bucket"
            if Key not in self.objects:
                raise FileNotFoundError(Key)
            return {"Body": BytesIO(self.objects[Key])}

        def delete_object(self, Bucket, Key):
            assert Bucket == "r2-staging-bucket"
            self.objects.pop(Key, None)

        def head_bucket(self, Bucket):
            if self.fail_head_bucket:
                raise ConnectionError("R2 endpoint unreachable")
            assert Bucket == "r2-staging-bucket"

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(worker, "SessionLocal", factory)
    monkeypatch.setattr("app.main.engine", engine)

    stub_r2 = _StubR2()
    monkeypatch.setattr(settings, "storage_provider", "s3")
    monkeypatch.setattr(settings, "storage_bucket", "r2-staging-bucket")
    monkeypatch.setattr(settings, "storage_region", "auto")
    monkeypatch.setattr(
        settings,
        "storage_endpoint_url",
        "https://acct123.r2.cloudflarestorage.com",
    )
    monkeypatch.setattr(settings, "auth_signing_secret", "staging-auth-signing-secret-32-chars")
    monkeypatch.setattr(storage, "_s3_client", lambda: stub_r2)

    client = TestClient(app)
    alice_token = client.post(
        "/api/v1/auth/register",
        json={"email": "r2-alice@example.com", "password": "StrongPassword123!", "display_name": "Alice"},
    ).json()["access_token"]
    bob_token = client.post(
        "/api/v1/auth/register",
        json={"email": "r2-bob@example.com", "password": "StrongPassword456!", "display_name": "Bob"},
    ).json()["access_token"]
    alice_headers = {"Authorization": f"Bearer {alice_token}"}
    bob_headers = {"Authorization": f"Bearer {bob_token}"}

    # Healthcheck succeeds; fails safely 503 if R2 head_bucket fails
    assert client.get("/ready").status_code == 200
    stub_r2.fail_head_bucket = True
    assert client.get("/ready").status_code == 503
    stub_r2.fail_head_bucket = False

    job = client.post(
        "/api/v1/jobs",
        headers=alice_headers,
        json={
            "title": "R2 Backend Engineer",
            "description": "FastAPI and Python.",
            "requirements": [{"text": "FastAPI", "kind": "required", "importance": 1}],
        },
    ).json()

    pdf_bytes = _make_pdf_bytes("SYNTHETIC R2 RESUME - Skills: FastAPI and PostgreSQL.")
    upload = client.post(
        f"/api/v1/jobs/{job['id']}/resume-batches",
        headers=alice_headers,
        files=[("files", ("synthetic-r2.pdf", pdf_bytes, "application/pdf"))],
    )
    assert upload.status_code == 202, upload.text
    resume_id = upload.json()["tasks"][0]["resume_id"]
    assert len(stub_r2.objects) == 1

    # Worker processes uploaded R2 object cleanly
    assert worker.process_one() is True
    with factory() as session:
        assert session.get(Resume, UUID(resume_id)).processing_status == TaskStatus.COMPLETED.value

    # Anonymous and cross-user access denied; owner download uses no-store
    assert client.get(f"/api/v1/resumes/{resume_id}/download").status_code == 401
    assert client.get(f"/api/v1/resumes/{resume_id}/download", headers=bob_headers).status_code == 404
    dl = client.get(f"/api/v1/resumes/{resume_id}/download", headers=alice_headers)
    assert dl.status_code == 200
    assert dl.content == pdf_bytes
    assert dl.headers["cache-control"] == "no-store"

    # Owner deletion removes R2 object cleanly
    assert client.delete(f"/api/v1/resumes/{resume_id}", headers=alice_headers).status_code == 204
    assert stub_r2.objects == {}
    engine.dispose()


def test_tigris_endpoint_detection_and_config_separation(tmp_path, monkeypatch):
    # Positive Tigris endpoints
    assert storage._is_tigris_endpoint("https://t3.storage.dev") is True
    assert storage._is_tigris_endpoint("https://resumeai.t3.storage.dev/") is True
    assert storage._is_tigris_endpoint("https://fly.storage.tigris.dev") is True
    assert storage._is_tigris_endpoint("https://resumeai.fly.storage.tigris.dev") is True

    # Negative / unrelated / lookalike endpoints must not match Tigris
    for non_tigris in (
        "",
        "https://s3.us-east-2.amazonaws.com",
        "https://acct123.r2.cloudflarestorage.com",
        "https://t3.storage.dev.attacker.invalid",
        "https://evil-t3.storage.dev",
        "https://fly.storage.tigris.dev.attacker.invalid",
        "https://tigris.dev",
    ):
        assert storage._is_tigris_endpoint(non_tigris) is False

    recorded_configs: list[dict[str, object]] = []
    recorded_clients: list[tuple[str, dict[str, object]]] = []
    recorded_uploads: list[tuple[tuple[object, ...], dict[str, object]]] = []

    class _FakeConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            recorded_configs.append(kwargs)

    class _FakeBoto3Client:
        def upload_file(self, *args, **kwargs):
            recorded_uploads.append((args, kwargs))

    def _fake_boto3_client(service_name, **kwargs):
        recorded_clients.append((service_name, kwargs))
        return _FakeBoto3Client()

    fake_config_mod = SimpleNamespace(Config=_FakeConfig)
    fake_botocore_mod = SimpleNamespace(config=fake_config_mod)
    monkeypatch.setitem(sys.modules, "botocore", fake_botocore_mod)
    monkeypatch.setitem(sys.modules, "botocore.config", fake_config_mod)
    monkeypatch.setitem(sys.modules, "boto3", SimpleNamespace(client=_fake_boto3_client))

    src = tmp_path / "tigris-sample.pdf"
    src.write_bytes(b"%PDF-1.4\n%synthetic\n")

    # 1) AWS S3: retains ServerSideEncryption=AES256 and no Tigris config override
    monkeypatch.setattr(settings, "storage_provider", "s3")
    monkeypatch.setattr(settings, "storage_bucket", "aws-bucket")
    monkeypatch.setattr(settings, "storage_region", "us-east-2")
    monkeypatch.setattr(settings, "storage_endpoint_url", "")
    monkeypatch.setattr(settings, "storage_access_key", "aws-ak")
    monkeypatch.setattr(settings, "storage_secret_key", "aws-sk")
    assert storage._s3_upload_extra_args() == {"ServerSideEncryption": "AES256"}
    storage.put_file(src, "aws-obj.pdf")

    # 2) Cloudflare R2: omits ServerSideEncryption and does not attach Tigris config
    monkeypatch.setattr(settings, "storage_bucket", "r2-bucket")
    monkeypatch.setattr(settings, "storage_region", "auto")
    monkeypatch.setattr(
        settings, "storage_endpoint_url", "https://acct123.r2.cloudflarestorage.com"
    )
    monkeypatch.setattr(settings, "storage_access_key", "r2-ak")
    monkeypatch.setattr(settings, "storage_secret_key", "r2-sk")
    assert storage._s3_upload_extra_args() is None
    storage.put_file(src, "r2-obj.pdf")

    # 3) Tigris: applies virtual addressing + when_required checksums and omits ServerSideEncryption
    monkeypatch.setattr(settings, "storage_bucket", "tigris-bucket")
    monkeypatch.setattr(settings, "storage_region", "auto")
    monkeypatch.setattr(settings, "storage_endpoint_url", "https://t3.storage.dev")
    monkeypatch.setattr(settings, "storage_access_key", "tid_synthetic")
    monkeypatch.setattr(settings, "storage_secret_key", "tsec_synthetic")
    assert storage._s3_upload_extra_args() is None
    storage.put_file(src, "tigris-obj.pdf")

    assert "config" not in recorded_clients[0][1]
    assert recorded_uploads[0][1] == {"ExtraArgs": {"ServerSideEncryption": "AES256"}}

    assert "config" not in recorded_clients[1][1]
    assert "ExtraArgs" not in recorded_uploads[1][1]

    tigris_client_kwargs = recorded_clients[2][1]
    assert tigris_client_kwargs["endpoint_url"] == "https://t3.storage.dev"
    assert tigris_client_kwargs["region_name"] == "auto"
    assert isinstance(tigris_client_kwargs["config"], _FakeConfig)
    assert recorded_configs == [
        {
            "s3": {"addressing_style": "virtual"},
            "request_checksum_calculation": "when_required",
            "response_checksum_validation": "when_required",
        }
    ]
    assert "ExtraArgs" not in recorded_uploads[2][1]


def test_tigris_upload_download_delete_healthcheck_and_access_control(monkeypatch):
    class _StubTigris:
        def __init__(self) -> None:
            self.objects: dict[str, bytes] = {}
            self.fail_head_bucket = False

        def upload_file(self, source, bucket, key, **kwargs):
            assert bucket == "tigris-staging-bucket"
            extra = kwargs.get("ExtraArgs") or {}
            assert "ServerSideEncryption" not in extra
            assert "ACL" not in extra
            self.objects[key] = Path(source).read_bytes()

        def download_file(self, bucket, key, destination):
            assert bucket == "tigris-staging-bucket"
            if key not in self.objects:
                raise FileNotFoundError(key)
            Path(destination).write_bytes(self.objects[key])

        def head_object(self, Bucket, Key):
            assert Bucket == "tigris-staging-bucket"
            if Key not in self.objects:
                raise FileNotFoundError(Key)
            return {}

        def get_object(self, Bucket, Key):
            assert Bucket == "tigris-staging-bucket"
            if Key not in self.objects:
                raise FileNotFoundError(Key)
            return {"Body": BytesIO(self.objects[Key])}

        def delete_object(self, Bucket, Key):
            assert Bucket == "tigris-staging-bucket"
            self.objects.pop(Key, None)

        def head_bucket(self, Bucket):
            if self.fail_head_bucket:
                raise ConnectionError("Tigris endpoint unreachable")
            assert Bucket == "tigris-staging-bucket"

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(worker, "SessionLocal", factory)
    monkeypatch.setattr("app.main.engine", engine)

    stub_tigris = _StubTigris()
    monkeypatch.setattr(settings, "storage_provider", "s3")
    monkeypatch.setattr(settings, "storage_bucket", "tigris-staging-bucket")
    monkeypatch.setattr(settings, "storage_region", "auto")
    monkeypatch.setattr(settings, "storage_endpoint_url", "https://t3.storage.dev")
    monkeypatch.setattr(settings, "auth_signing_secret", "staging-auth-signing-secret-32-chars")
    monkeypatch.setattr(storage, "_s3_client", lambda: stub_tigris)

    client = TestClient(app)
    alice_token = client.post(
        "/api/v1/auth/register",
        json={"email": "tigris-alice@example.com", "password": "StrongPassword123!", "display_name": "Alice"},
    ).json()["access_token"]
    bob_token = client.post(
        "/api/v1/auth/register",
        json={"email": "tigris-bob@example.com", "password": "StrongPassword456!", "display_name": "Bob"},
    ).json()["access_token"]
    alice_headers = {"Authorization": f"Bearer {alice_token}"}
    bob_headers = {"Authorization": f"Bearer {bob_token}"}

    # Healthcheck succeeds; fails 503 if Tigris head_bucket fails
    assert client.get("/ready").status_code == 200
    stub_tigris.fail_head_bucket = True
    assert client.get("/ready").status_code == 503
    stub_tigris.fail_head_bucket = False

    job = client.post(
        "/api/v1/jobs",
        headers=alice_headers,
        json={
            "title": "Tigris Backend Engineer",
            "description": "Python and SQL.",
            "requirements": [{"text": "Python", "kind": "required", "importance": 1}],
        },
    ).json()

    pdf_bytes = _make_pdf_bytes("SYNTHETIC TIGRIS RESUME - Skills: Python and SQL.")
    upload = client.post(
        f"/api/v1/jobs/{job['id']}/resume-batches",
        headers=alice_headers,
        files=[("files", ("synthetic-tigris.pdf", pdf_bytes, "application/pdf"))],
    )
    assert upload.status_code == 202, upload.text
    resume_id = upload.json()["tasks"][0]["resume_id"]
    assert len(stub_tigris.objects) == 1

    # Worker processes uploaded Tigris object cleanly
    assert worker.process_one() is True
    with factory() as session:
        assert session.get(Resume, UUID(resume_id)).processing_status == TaskStatus.COMPLETED.value

    # Unauthenticated and cross-user access denied; owner download uses no-store
    assert client.get(f"/api/v1/resumes/{resume_id}/download").status_code == 401
    assert client.get(f"/api/v1/resumes/{resume_id}/download", headers=bob_headers).status_code == 404
    assert client.delete(f"/api/v1/resumes/{resume_id}", headers=bob_headers).status_code == 404

    dl = client.get(f"/api/v1/resumes/{resume_id}/download", headers=alice_headers)
    assert dl.status_code == 200
    assert dl.content == pdf_bytes
    assert dl.headers["cache-control"] == "no-store"

    # Missing object returns 404 RESUME_FILE_NOT_FOUND
    saved_key = next(iter(stub_tigris.objects.keys()))
    saved_payload = stub_tigris.objects.pop(saved_key)
    missing = client.get(f"/api/v1/resumes/{resume_id}/download", headers=alice_headers)
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "RESUME_FILE_NOT_FOUND"
    stub_tigris.objects[saved_key] = saved_payload

    # Owner deletion removes Tigris object cleanly
    assert client.delete(f"/api/v1/resumes/{resume_id}", headers=alice_headers).status_code == 204
    assert stub_tigris.objects == {}
    engine.dispose()

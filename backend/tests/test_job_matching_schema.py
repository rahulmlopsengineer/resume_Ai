import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from app.ai import job_requirement_extractor
from app.db.base import Base
from app.api import routes
from app.core.config import settings
from app.main import app
from app.models.entities import Job, JobMatchingSchema as JobMatchingSchemaRecord, JobRequirement, RequirementKind, User
from app.schemas.job_matching import JobSkillRequirement
from app.services.job_matching_schema import build_schema, current_schema


def test_deterministic_job_schema_preserves_aliases_and_unknown_requirements():
    job = SimpleNamespace(
        id=uuid4(), title="AI Engineer",
        description="Build AI systems; 2 years of experience",
        requirements=[
            SimpleNamespace(id=uuid4(), text="JS", kind=RequirementKind.REQUIRED, importance=4),
            SimpleNamespace(id=uuid4(), text="NLP", kind=RequirementKind.PREFERRED, importance=2),
            SimpleNamespace(id=uuid4(), text="RAG evaluation", kind=RequirementKind.REQUIRED, importance=1),
        ],
    )
    schema = build_schema(job, 1)
    normalized = {item.source_text: (item.canonical_name, item.kind) for item in schema.requirements}
    assert normalized == {
        "JS": ("javascript", "required"),
        "NLP": ("nlp", "preferred"),
        "RAG evaluation": (None, "required"),
    }
    assert schema.experience_requirements == ["2 years"]
    assert schema.role["seniority"] is None
    assert schema.validation["status"] == "validated"


def test_schema_rejects_unapproved_skill_alias():
    with pytest.raises(ValueError, match="approved taxonomy alias"):
        JobSkillRequirement(
            source_text="Python", canonical_name="python", aliases=["PyTorch"],
            kind="required", importance=1, supported=True,
        )


def test_job_schema_versions_when_source_changes():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        user = User(id=uuid4(), email="schema-test@example.invalid", display_name="Recruiter")
        job = Job(title="Developer", description="Build Python services", created_by_id=user.id)
        job.requirements.append(JobRequirement(text="Python", kind=RequirementKind.REQUIRED, importance=2))
        session.add_all([user, job])
        session.flush()
        first, first_row = current_schema(session, job)
        assert first.job_revision == 1 and first_row is not None
        same, same_row = current_schema(session, job)
        assert same.job_revision == 1 and same_row.id == first_row.id
        job.description = "Build Java services"
        second, second_row = current_schema(session, job)
        assert second.job_revision == 2 and second_row.source_fingerprint != first_row.source_fingerprint
    engine.dispose()


def test_local_extractor_validates_response_and_keeps_model_metadata(monkeypatch):
    job = SimpleNamespace(
        id=str(uuid4()), title="AI Engineer", description="Build Python systems",
        requirements=[SimpleNamespace(id=uuid4(), text="Python", kind=RequirementKind.REQUIRED, importance=3)],
    )
    deterministic = build_schema(job, 1)
    monkeypatch.setattr(job_requirement_extractor, "generate", lambda *args, **kwargs: {"response": json.dumps(deterministic.model_dump(mode="json"))})
    schema, model = job_requirement_extractor.extract_job_schema(
        str(job.id), job.title, job.description,
        [{"text": "Python", "kind": "required", "importance": 3}],
        deterministic.source["source_fingerprint"],
        {"model": "gemma3:1b", "base_url": "http://localhost:11434"},
    )
    assert schema.requirements[0].canonical_name == "python"
    assert model == "gemma3:1b"


def test_authenticated_api_persists_schema_revisions_and_falls_back_without_ollama(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    recruiter_id = uuid4()
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "job-schema-token")
    monkeypatch.setattr(settings, "ingestion_user_id", str(recruiter_id))
    client = TestClient(app)
    headers = {"Authorization": "Bearer job-schema-token"}
    created = client.post("/api/v1/jobs", headers=headers, json={
        "title": "Python Engineer", "description": "Build Python services",
        "requirements": [{"text": "Python", "kind": "required", "importance": 3}],
    })
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]
    first = client.get(f"/api/v1/jobs/{job_id}/matching-schema", headers=headers)
    assert first.status_code == 200 and first.json()["schema_revision"] == 1
    changed = client.patch(f"/api/v1/jobs/{job_id}", headers=headers, json={"description": "Build Python and SQL services"})
    assert changed.status_code == 200
    second = client.get(f"/api/v1/jobs/{job_id}/matching-schema", headers=headers)
    assert second.status_code == 200 and second.json()["schema_revision"] == 2
    saved = client.post(f"/api/v1/jobs/{job_id}/matching-schema", headers=headers, json={"schema": second.json()["schema"], "model_provider": "deterministic", "model_name": None, "prompt_version": "job-requirements-v1"})
    assert saved.status_code == 201, saved.text
    assert saved.json()["schema_revision"] == 3
    unavailable = client.post(f"/api/v1/jobs/{job_id}/matching-schema/extract", headers=headers)
    assert unavailable.status_code == 409
    with factory() as session:
        rows = session.query(JobMatchingSchemaRecord).all()
        assert [row.job_revision for row in rows] == [1, 2, 3]
        assert all(row.model_provider == "deterministic" for row in rows)
    engine.dispose()

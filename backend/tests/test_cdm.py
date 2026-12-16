from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import routes
from app.core.config import settings
from app.db.base import Base
from app.main import app
from app.models.entities import Application, Candidate, CDMSnapshot, Job, JobRequirement, ProcessingBatch, ProcessingTask, RequirementKind, Resume, ResumeExtraction, StructuredResume, TaskStatus, User


def make_cdm_client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    user_id = uuid4()
    monkeypatch.setattr(settings, "ingestion_api_token", "cdm-recruiter-token")
    monkeypatch.setattr(settings, "ingestion_user_id", str(user_id))
    with factory.begin() as session:
        user = User(id=user_id, email="cdm-test@example.invalid", display_name="Recruiter")
        job = Job(title="Data Engineer", description="Build reliable Python pipelines", created_by_id=user_id)
        job.requirements.append(JobRequirement(text="Python", kind=RequirementKind.REQUIRED, importance=3))
        candidate = Candidate(display_name="Synthetic Candidate")
        session.add_all([user, job, candidate])
        session.flush()
        resume = Resume(candidate_id=candidate.id, storage_key="test/resume.pdf", content_sha256="0" * 64, media_type="application/pdf", processing_status="completed", original_filename="resume.pdf")
        session.add(resume)
        session.flush()
        batch = ProcessingBatch(job_id=job.id, created_by_id=user_id, total_files=1)
        session.add(batch)
        session.flush()
        session.add(ProcessingTask(batch_id=batch.id, resume_id=resume.id, status=TaskStatus.COMPLETED))
        extraction = ResumeExtraction(resume_id=resume.id, extracted_text="Skills\nPython", cleaned_text="Skills\nPython", page_data=[{"page_number": 1, "text": "Skills\nPython"}], parser_version="test", cleaning_version="test", extraction_status="completed")
        session.add(extraction)
        session.flush()
        structured = StructuredResume(resume_id=resume.id, extraction_id=extraction.id, schema_version="resumeai-resume-v1", parser_name="test", processing_status="completed", structured_data={
            "skills": [{"canonical_name": "python", "taxonomy_version": "resumeai-skills-v2", "evidence": [{"source_text": "Python", "page_number": 1, "start_offset": 7, "end_offset": 13, "section": "skills"}]}],
            "education": [], "work_experience": [], "internships": [], "projects": [], "certifications": [], "languages": [],
            "extraction_metadata": {"parser": "test", "page_count": 1}, "evidence": [],
        })
        session.add_all([structured, Application(job_id=job.id, candidate_id=candidate.id)])
        job_id, candidate_id = job.id, candidate.id
    return engine, factory, TestClient(app), {"Authorization": "Bearer cdm-recruiter-token"}, job_id, candidate_id


def test_cdm_schema_and_job_snapshot_are_authenticated_and_versioned(monkeypatch):
    engine, factory, client, headers, job_id, _candidate_id = make_cdm_client(monkeypatch)
    assert client.get("/api/v1/cdm/schema").status_code == 401
    schema = client.get("/api/v1/cdm/schema", headers=headers)
    assert schema.status_code == 200
    assert schema.json()["schema_version"] == "resumeai-cdm-v1"
    path = f"/api/v1/jobs/{job_id}/cdm"
    first = client.get(path, headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["revision"] == 1
    assert first.json()["requirements"][0]["importance"] == 3
    second = client.get(path, headers=headers)
    assert second.json()["revision"] == 1
    with factory.begin() as session:
        job = session.get(Job, job_id)
        job.description = "Changed source description"
    updated = client.get(path, headers=headers)
    assert updated.json()["revision"] == 2
    with factory() as session:
        snapshots = session.scalars(select(CDMSnapshot).where(CDMSnapshot.entity_type == "job", CDMSnapshot.entity_id == str(job_id))).all()
        assert len(snapshots) == 2
    engine.dispose()


def test_candidate_cdm_keeps_evidence_offsets_and_does_not_claim_proficiency(monkeypatch):
    engine, _factory, client, headers, job_id, candidate_id = make_cdm_client(monkeypatch)
    response = client.get(f"/api/v1/jobs/{job_id}/candidates/{candidate_id}/cdm", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["entity_type"] == "candidate_resume"
    assert payload["revision"] == 1
    assert payload["skills"][0]["evidence"][0]["start_offset"] == 7
    assert payload["personal_information"] is None
    assert "proficiency" not in payload["skills"][0]
    global_response = client.get(f"/api/v1/candidates/{candidate_id}/cdm", headers=headers)
    assert global_response.status_code == 200, global_response.text
    assert global_response.json()["resume_id"] == payload["resume_id"]
    engine.dispose()


def test_candidate_cdm_is_scoped_to_owned_job(monkeypatch):
    engine, _factory, client, headers, _job_id, candidate_id = make_cdm_client(monkeypatch)
    response = client.get(f"/api/v1/jobs/{uuid4()}/candidates/{candidate_id}/cdm", headers=headers)
    assert response.status_code == 404
    engine.dispose()

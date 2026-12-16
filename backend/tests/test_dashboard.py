from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import routes
from app.core.config import settings
from app.db.base import Base
from app.main import app
from app.models.entities import Application, Candidate, Job, ProcessingBatch, ProcessingTask, Resume, TaskStatus, User


def test_dashboard_review_notes_owner_and_csv_flow(monkeypatch):
    assert routes.csv_safe("=2+2") == "'=2+2"
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "phase4-test-token")
    actor_id = uuid4()
    monkeypatch.setattr(settings, "ingestion_user_id", str(actor_id))
    headers = {"Authorization": "Bearer phase4-test-token"}
    client = TestClient(app)

    created = client.post("/api/v1/jobs", headers=headers, json={
        "title": "Platform Engineer", "description": "Python services and SQL systems",
        "requirements": [{"text": "Python", "kind": "required", "importance": 4}],
    })
    assert created.status_code == 201, created.text
    job_id = UUID(created.json()["id"])
    assert created.json()["requirements"][0]["support_status"] == "supported"
    rejected = client.post("/api/v1/jobs", headers=headers, json={
        "title": "Restricted", "description": "Must not use protected criteria",
        "requirements": [{"text": "Age below 35", "kind": "required"}],
    })
    assert rejected.status_code == 422

    candidate_id, resume_id, application_id = uuid4(), uuid4(), uuid4()
    with factory.begin() as session:
        candidate = Candidate(id=candidate_id, display_name="Candidate One")
        session.add(candidate)
        session.flush()
        session.add(Resume(id=resume_id, candidate_id=candidate_id, storage_key="private/test.pdf", content_sha256="c" * 64, media_type="application/pdf", original_filename="candidate.pdf", processing_status=TaskStatus.COMPLETED.value))
        session.add(Application(id=application_id, job_id=job_id, candidate_id=candidate_id))
        batch = ProcessingBatch(job_id=job_id, created_by_id=actor_id, total_files=1)
        session.add(batch)
        session.flush()
        session.add(ProcessingTask(batch_id=batch.id, resume_id=resume_id, status=TaskStatus.COMPLETED))
        other_user_id = uuid4()
        session.add(User(id=other_user_id, email=f"other-{other_user_id}@local.invalid", display_name="Other", role="recruiter"))
        session.add(Job(id=uuid4(), title="Private role", description="private", created_by_id=other_user_id))

    summary = client.get("/api/v1/dashboard/summary", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["jobs"] == 1
    assert summary.json()["candidates"] == 1
    assert summary.json()["processed_resumes"] == 1
    jobs = client.get("/api/v1/jobs", headers=headers).json()
    assert jobs["total"] == 1

    candidates = client.get(f"/api/v1/jobs/{job_id}/candidates", headers=headers)
    assert candidates.status_code == 200
    assert candidates.json()["total"] == 1
    assert candidates.json()["items"][0]["candidate_ref"].startswith("C-")

    profile_url = f"/api/v1/jobs/{job_id}/candidates/{candidate_id}"
    assert client.get(profile_url, headers=headers).status_code == 200
    status = client.patch(f"/api/v1/applications/{application_id}/review-status", headers=headers, json={"review_status": "shortlisted"})
    assert status.status_code == 200 and status.json()["review_status"] == "shortlisted"
    note = client.post(f"/api/v1/applications/{application_id}/notes", headers=headers, json={"notes": "Review the Python service work."})
    assert note.status_code == 201
    edited = client.patch(f"/api/v1/applications/{application_id}/notes/{note.json()['note_id']}", headers=headers, json={"notes": "Discuss Python service ownership."})
    assert edited.status_code == 200
    assert "ownership" in edited.json()["notes"]
    history = client.get(f"/api/v1/applications/{application_id}/review-history", headers=headers).json()["items"]
    assert {event["action"] for event in history} >= {"review_status_changed", "recruiter_note_added", "recruiter_note_updated"}
    assert client.patch(f"/api/v1/applications/{application_id}/notes/{note.json()['note_id']}", headers={"Authorization": "Bearer phase4-test-token"}, json={"notes": "not mine"}).status_code == 200

    export = client.get(f"/api/v1/jobs/{job_id}/exports/candidates.csv", headers=headers)
    assert export.status_code == 200
    assert "candidate_ref" in export.text and "shortlisted" in export.text
    assert "candidate.pdf" not in export.text

    outsider = client.get(f"/api/v1/jobs/{uuid4()}", headers=headers)
    assert outsider.status_code == 404
    assert client.patch(f"/api/v1/jobs/{job_id}", headers=headers, json={"title": "Updated platform role"}).json()["title"] == "Updated platform role"
    engine.dispose()


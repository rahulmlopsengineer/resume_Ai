from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import routes
from app.core.config import settings
from app.db.base import Base
from app.main import app
from app.models.entities import Job, RecruiterChatMessage, RecruiterChatSession


def make_client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "chat-test-token")
    monkeypatch.setattr(settings, "ingestion_user_id", str(uuid4()))
    return engine, factory, TestClient(app), {"Authorization": "Bearer chat-test-token"}


def test_chat_draft_is_persistent_and_creates_job_only_after_confirmation(monkeypatch):
    engine, factory, client, headers = make_client(monkeypatch)
    assert client.get("/api/v1/recruiter-chat/sessions").status_code == 401
    created = client.post("/api/v1/recruiter-chat/sessions", headers=headers)
    assert created.status_code == 201, created.text
    chat_id = created.json()["id"]

    response = client.post(f"/api/v1/recruiter-chat/sessions/{chat_id}/messages", headers=headers, json={
        "content": "Create a job for a Senior Python Engineer with Python and preferred PostgreSQL",
    })
    assert response.status_code == 200, response.text
    draft = response.json()["pending_action"]
    assert draft["title"] == "Senior Python Engineer"
    assert {item["text"] for item in draft["requirements"]} == {"python", "postgresql"}
    assert next(item for item in draft["requirements"] if item["text"] == "postgresql")["kind"] == "preferred"
    with factory() as session:
        assert session.scalar(select(Job)) is None

    refreshed = client.get(f"/api/v1/recruiter-chat/sessions/{chat_id}", headers=headers)
    assert refreshed.json()["pending_action"]["id"] == draft["id"]
    confirmed = client.post(f"/api/v1/recruiter-chat/sessions/{chat_id}/confirm", headers=headers, json={"action_id": draft["id"]})
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    job_id = UUID(body["job"]["id"])
    assert body["job"]["title"] == "Senior Python Engineer"
    assert body["session"]["active_job_id"] == str(job_id)
    duplicate = client.post(f"/api/v1/recruiter-chat/sessions/{chat_id}/confirm", headers=headers, json={"action_id": draft["id"]})
    assert duplicate.status_code == 200
    assert duplicate.json()["job"]["id"] == str(job_id)
    assert duplicate.json()["idempotent_replay"] is True
    with factory() as session:
        assert len(session.scalars(select(Job)).all()) == 1
        assert len(session.scalars(select(RecruiterChatMessage)).all()) == 3
        assert session.scalar(select(RecruiterChatSession).where(RecruiterChatSession.id == UUID(chat_id))).active_job_id == job_id
    engine.dispose()


def test_chat_sessions_are_scoped_to_authenticated_recruiter(monkeypatch):
    engine, _factory, client, headers = make_client(monkeypatch)
    created = client.post("/api/v1/recruiter-chat/sessions", headers=headers)
    foreign_id = created.json()["id"]
    monkeypatch.setattr(settings, "ingestion_user_id", str(uuid4()))
    assert client.get(f"/api/v1/recruiter-chat/sessions/{foreign_id}", headers=headers).status_code == 404
    engine.dispose()


def test_chat_sets_owned_job_context_and_runs_existing_matching_service(monkeypatch):
    engine, _factory, client, headers = make_client(monkeypatch)
    job = client.post("/api/v1/jobs", headers=headers, json={
        "title": "Synthetic Analyst", "description": "Use Python and SQL to report operations.",
        "requirements": [{"text": "Python", "kind": "required", "importance": 2}],
    })
    assert job.status_code == 201, job.text
    chat = client.post("/api/v1/recruiter-chat/sessions", headers=headers).json()
    context = client.post(f"/api/v1/recruiter-chat/sessions/{chat['id']}/messages", headers=headers, json={
        "content": "Use this job as the conversation context.", "job_id": job.json()["id"],
    })
    assert context.status_code == 200, context.text
    assert context.json()["active_job_id"] == job.json()["id"]
    run = client.post(f"/api/v1/recruiter-chat/sessions/{chat['id']}/messages", headers=headers, json={"content": "Run matching analysis"})
    assert run.status_code == 200, run.text
    assert "0 resume(s) analyzed" in run.json()["messages"][-1]["content"]
    engine.dispose()


def test_chat_job_updates_require_review_and_confirmation_is_retry_safe(monkeypatch):
    engine, factory, client, headers = make_client(monkeypatch)
    created = client.post("/api/v1/jobs", headers=headers, json={
        "title": "Junior Analyst", "description": "Original description", "requirements": [],
    })
    chat = client.post("/api/v1/recruiter-chat/sessions", headers=headers).json()
    client.post(f"/api/v1/recruiter-chat/sessions/{chat['id']}/messages", headers=headers, json={
        "content": "Use this job as the conversation context.", "job_id": created.json()["id"],
    })
    drafted = client.post(f"/api/v1/recruiter-chat/sessions/{chat['id']}/messages", headers=headers, json={
        "content": "Update the job description to Build reliable Python APIs.",
    })
    assert drafted.status_code == 200, drafted.text
    pending = drafted.json()["pending_action"]
    assert pending["type"] == "update_job"
    assert pending["description"] == "Build reliable Python APIs."
    assert client.get(f"/api/v1/jobs/{created.json()['id']}", headers=headers).json()["description"] == "Original description"

    saved_draft = client.patch(f"/api/v1/recruiter-chat/sessions/{chat['id']}/draft", headers=headers, json={
        "title": pending["title"], "description": pending["description"], "requirements": pending["requirements"],
    })
    action_id = saved_draft.json()["pending_action"]["id"]
    result = client.post(f"/api/v1/recruiter-chat/sessions/{chat['id']}/confirm", headers=headers, json={"action_id": action_id})
    assert result.status_code == 200, result.text
    assert result.json()["job"]["description"] == "Build reliable Python APIs."
    replay = client.post(f"/api/v1/recruiter-chat/sessions/{chat['id']}/confirm", headers=headers, json={"action_id": action_id})
    assert replay.status_code == 200
    assert replay.json()["job"]["id"] == created.json()["id"]
    assert replay.json()["idempotent_replay"] is True
    with factory() as session:
        jobs = session.scalars(select(Job)).all()
        assert len(jobs) == 1
    engine.dispose()

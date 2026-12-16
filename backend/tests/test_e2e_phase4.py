from io import BytesIO
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import routes
from app.core.config import settings
from app.db.base import Base
from app.main import app
from app.models.entities import Application, StructuredResume, User
from app import worker


def synthetic_resume(text: str) -> bytes:
    output = BytesIO()
    pdf = canvas.Canvas(output)
    pdf.drawString(60, 720, text)
    pdf.save()
    return output.getvalue()


def test_complete_synthetic_review_workflow(tmp_path, monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(worker, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "phase4-e2e-token")
    monkeypatch.setattr(settings, "ingestion_user_id", str(uuid4()))
    monkeypatch.setattr(settings, "resume_storage_dir", str(tmp_path / "private"))
    headers = {"Authorization": "Bearer phase4-e2e-token"}
    client = TestClient(app)

    created = client.post("/api/v1/jobs", headers=headers, json={
        "title": "Synthetic Python Engineer",
        "description": "Build Python services and maintain PostgreSQL data stores.",
        "requirements": [{"text": "Python", "kind": "required", "importance": 4}],
    })
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]

    upload = client.post(f"/api/v1/jobs/{job_id}/resume-batches", headers=headers, files={
        "files": ("synthetic-candidate.pdf", synthetic_resume("Skills: Python. Built Python services with PostgreSQL."), "application/pdf"),
    })
    assert upload.status_code == 202, upload.text
    batch = upload.json()
    assert worker.process_one() is True
    assert client.get(f"/api/v1/batches/{batch['batch_id']}", headers=headers).json()["counts"]["completed"] == 1
    assert client.get(f"/api/v1/jobs/{job_id}", headers=headers).json()["processing_summary"]["eligible_for_matching"] == 1
    with factory() as session:
        structured = session.scalar(select(StructuredResume))
        assert structured is not None
        assert structured.structured_data["skills"][0]["canonical_name"] == "python"
        assert structured.structured_data["extraction_metadata"]["parser_version"]

    run = client.post(f"/api/v1/jobs/{job_id}/matching-analyses", headers=headers)
    assert run.status_code == 201, run.text
    assert run.json()["analyzed_count"] == 1
    run_id = run.json()["run_id"]
    candidate_id = batch["tasks"][0]["resume_id"]
    with factory() as session:
        application = session.scalar(select(Application).where(Application.job_id == UUID(job_id)))
        application_id = str(application.id)
        candidate_id = str(application.candidate_id)

    result_list = client.get(f"/api/v1/jobs/{job_id}/candidates?analysis_run_id={run_id}", headers=headers)
    assert result_list.status_code == 200 and result_list.json()["total"] == 1
    assert result_list.json()["items"][0]["analysis"]["required_skill_coverage"] == 1
    profile_url = f"/api/v1/jobs/{job_id}/candidates/{candidate_id}?analysis_run_id={run_id}"
    profile = client.get(profile_url, headers=headers)
    assert profile.status_code == 200
    assert profile.json()["analysis"]["skill_evidence"]["python"][0]["page_number"] == 1
    assert client.get(f"/api/v1/resumes/{batch['tasks'][0]['resume_id']}/extraction", headers=headers).status_code == 200

    status = client.patch(f"/api/v1/applications/{application_id}/review-status", headers=headers, json={"review_status": "shortlisted"})
    assert status.status_code == 200 and status.json()["review_status"] == "shortlisted"
    note = client.post(f"/api/v1/applications/{application_id}/notes", headers=headers, json={"notes": "Discuss the synthetic Python service example."})
    assert note.status_code == 201
    assert client.get(profile_url, headers=headers).json()["notes"][0]["notes"].startswith("Discuss")
    export = client.get(f"/api/v1/jobs/{job_id}/exports/candidates.csv?analysis_run_id={run_id}", headers=headers)
    assert export.status_code == 200
    assert "candidate_ref" in export.text and "shortlisted" in export.text
    assert "synthetic-candidate.pdf" not in export.text

    other_user_id = uuid4()
    with factory.begin() as session:
        session.add(User(id=other_user_id, email=f"other-{other_user_id}@local.invalid", display_name="Other recruiter"))
    monkeypatch.setattr(settings, "ingestion_user_id", str(other_user_id))
    assert client.get(f"/api/v1/jobs/{job_id}", headers=headers).status_code == 404
    assert client.get(profile_url, headers=headers).status_code == 404
    assert client.get(f"/api/v1/jobs/{job_id}/exports/candidates.csv", headers=headers).status_code == 404
    engine.dispose()


def test_reanalysis_includes_every_completed_resume_from_folder_batches(
    tmp_path, monkeypatch
):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(worker, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "batch-analysis-token")
    monkeypatch.setattr(settings, "ingestion_user_id", str(uuid4()))
    monkeypatch.setattr(settings, "resume_storage_dir", str(tmp_path / "private"))
    client = TestClient(app)
    headers = {"Authorization": "Bearer batch-analysis-token"}

    job_response = client.post(
        "/api/v1/jobs",
        headers=headers,
        json={
            "title": "Synthetic Data Engineer",
            "description": "Build Python and PostgreSQL data systems.",
            "requirements": [{"text": "Python", "kind": "required", "importance": 3}],
        },
    )
    assert job_response.status_code == 201, job_response.text
    job_id = job_response.json()["id"]

    # One folder upload is submitted in a single batch and every file is processed.
    first_batch = client.post(
        f"/api/v1/jobs/{job_id}/resume-batches",
        headers=headers,
        files=[
            ("files", ("synthetic-one.pdf", synthetic_resume("Python and PostgreSQL engineer."), "application/pdf")),
            ("files", ("synthetic-two.pdf", synthetic_resume("Python analytics engineer."), "application/pdf")),
        ],
    )
    assert first_batch.status_code == 202, first_batch.text
    assert worker.process_one() is True
    assert worker.process_one() is True
    assert worker.process_one() is False

    first = client.post(
        f"/api/v1/jobs/{job_id}/matching-analyses", headers=headers
    )
    assert first.status_code == 201, first.text
    assert first.json()["analyzed_count"] == 2

    # A later folder upload followed by another run creates a new snapshot over
    # all completed resumes, not only the newest batch.
    second_batch = client.post(
        f"/api/v1/jobs/{job_id}/resume-batches",
        headers=headers,
        files=[
            ("files", ("synthetic-three.pdf", synthetic_resume("Python platform engineer."), "application/pdf")),
        ],
    )
    assert second_batch.status_code == 202, second_batch.text
    assert worker.process_one() is True
    second = client.post(
        f"/api/v1/jobs/{job_id}/matching-analyses", headers=headers
    )
    assert second.status_code == 201, second.text
    assert second.json()["run_id"] != first.json()["run_id"]
    assert second.json()["analyzed_count"] == 3

    engine.dispose()

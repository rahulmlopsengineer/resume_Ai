import unittest
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine

from app.main import app
from app.schemas.jobs import JobCreate
from app.schemas.candidates import ReviewStatusUpdate
from app.models.entities import ReviewStatus
from app.db.base import Base


class FoundationTests(unittest.TestCase):
    def test_health_endpoint(self):
        response = TestClient(app).get("/api/v1/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_job_schema_accepts_valid_job(self):
        job = JobCreate(title="Data Engineer", description="Build pipelines", created_by_id=uuid4())
        self.assertEqual(job.title, "Data Engineer")
        self.assertEqual(job.requirements, [])

    def test_job_schema_rejects_empty_title(self):
        with self.assertRaises(ValidationError):
            JobCreate(title="", description="Build pipelines", created_by_id=uuid4())

    def test_review_status_is_separate_human_decision(self):
        review = ReviewStatusUpdate(review_status=ReviewStatus.SHORTLISTED)
        self.assertEqual(review.review_status, ReviewStatus.SHORTLISTED)

    def test_database_models_create_schema(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        self.assertEqual(set(Base.metadata.tables), {
            "users", "jobs", "job_requirements", "candidates", "resumes", "applications", "recruiter_reviews",
            "processing_batches", "processing_tasks", "resume_extractions",
            "match_analyses", "audit_events", "structured_resumes", "cdm_snapshots", "model_install_tasks",
            "model_feature_settings", "model_test_runs", "ai_provider_configs", "user_sessions", "recruiter_chat_sessions", "recruiter_chat_messages", "recruiter_chat_actions", "job_matching_schemas",
        })
        engine.dispose()


if __name__ == "__main__":
    unittest.main()

from io import BytesIO
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import routes
from app.core.config import settings
from app.db.base import Base
from app.ingestion.cleaner import clean_text
from app.ingestion.parser import parse_document
from app.ingestion.structurer import normalize_resume
from app.main import app
from app.matching.baseline import tfidf_similarities
from app.matching.analysis import ResumeMatchInput, analyze_job_resumes
from app.matching.embeddings import semantic_review_candidates
from app.matching.features import matching_text
from app.matching.skills import extract_skill_mentions, skills_in_text
from app.models.entities import Application, Candidate, CDMSnapshot, JobMatchingSchema, MatchAnalysis, Resume, ResumeExtraction, StructuredResume, TaskStatus


def make_pdf(text: str) -> bytes:
    buffer = BytesIO()
    page = canvas.Canvas(buffer)
    page.drawString(72, 720, text)
    page.save()
    return buffer.getvalue()


def test_tfidf_baseline_distinguishes_related_and_unrelated_resumes():
    scores = tfidf_similarities("Python SQL data pipelines", ["Python SQL pipeline engineer", "medieval art history"])
    assert scores.scores[0] > scores.scores[1]
    assert scores.scores[0] > 0
    assert scores.sklearn_version
    assert scores.vectorizer_config["ngram_range"] == [1, 2]


def test_skill_aliases_and_evidence_keep_page_and_offsets():
    assert set(skills_in_text("Python, JS, ECMAScript, K8s, and C++")) == {"python", "javascript", "kubernetes", "c++"}
    evidence = extract_skill_mentions([{"page_number": 4, "text": "Skills\nPython\nProjects\nUsed C++ in a demo"}])
    python_mention = evidence["python"][0]
    assert python_mention["page_number"] == 4
    assert python_mention["section"] == "skills"
    assert python_mention["evidence_type"] == "skill_mentioned"
    assert python_mention["start_offset"] < python_mention["end_offset"]

    private_evidence = extract_skill_mentions([{"page_number": 1, "text": "Email: python@example.com\nAge: Python\nSkills\nPython"}])
    assert len(private_evidence["python"]) == 1
    assert "python@example.com" not in private_evidence["python"][0]["excerpt"]
    assert "Age: Python" not in private_evidence["python"][0]["excerpt"]
    assert "gender: nonbinary" not in matching_text("gender: nonbinary\nPython projects")
    assert "2018 - 2023" in matching_text("2018 - 2023 Python developer\nCall +1 212-555-1234")
    assert "+1 212-555-1234" not in matching_text("2018 - 2023 Python developer\nCall +1 212-555-1234")


def test_semantic_candidate_is_review_only_and_keeps_source_offsets():
    requirement = SimpleNamespace(
        id=uuid4(),
        text="REST API design",
        kind=SimpleNamespace(value="required"),
        importance=2,
    )

    class FakeEmbeddingProvider:
        provider = "synthetic_test"
        model = "fixture-v1"
        version = "fixture-digest"

        def embed(self, texts: list[str]) -> list[list[float]]:
            return [
                [1.0, 0.0]
                if "REST" in text
                else [0.0, 1.0]
                for text in texts
            ]

    page_text = "  Built RESTful services for internal clients with documented versioning."
    matches = semantic_review_candidates(
        [requirement],
        [{"page_number": 3, "text": page_text}],
        page_text,
        FakeEmbeddingProvider(),
        threshold=0.8,
    )
    assert len(matches) == 1
    match = matches[0]
    assert match["status"] == "needs_recruiter_review"
    assert match["match_method"] == "semantic_embedding_candidate"
    assert match["source_passage"]["page_number"] == 3
    start = match["source_passage"]["start_offset"]
    end = match["source_passage"]["end_offset"]
    assert page_text[start:end].startswith("Built RESTful services")
    assert "not qualification evidence" in match["uncertainty"]


def test_negated_skill_is_not_positive_coverage_even_with_old_cdm_mentions():
    page = {"page_number": 2, "text": "Skills\nNo experience with Python.\nBuilt a PostgreSQL service."}
    extracted = extract_skill_mentions([page])
    assert extracted["python"][0]["polarity"] == "negative"
    assert extracted["postgresql"][0]["polarity"] == "positive"
    requirement = SimpleNamespace(id="python", text="Python", kind=SimpleNamespace(value="required"), importance=1)
    resume = ResumeMatchInput(
        "r1", "a1", "e1", page["text"], [page], "completed", [], "test", "test",
        cdm_skill_mentions={"python": [{"matched_text": "Python"}]},
    )
    result = analyze_job_resumes("Python engineer", [requirement], [resume])[0]
    assert result["required_skill_coverage"] == 0.0
    assert result["matched_requirements"] == []
    unresolved = result["unresolved_requirements"][0]
    assert unresolved["status"] == "unresolved"
    assert unresolved["negative_evidence"][0]["page_number"] == 2
    assert "python" not in result["skill_evidence"]


def test_chunk_tfidf_matches_whole_corpus_scores():
    requirement = SimpleNamespace(id="r", text="Python data engineering", kind=SimpleNamespace(value="required"), importance=1)
    resumes = [
        ResumeMatchInput(f"r{i}", f"a{i}", f"e{i}", text, [{"page_number": 1, "text": text}], "completed", [], "test", "test")
        for i, text in enumerate(("Python pipelines and SQL", "Python SQL analyst", "Art history and painting"))
    ]
    whole = analyze_job_resumes("Python data engineer", [requirement], resumes)
    first_chunk = analyze_job_resumes("Python data engineer", [requirement], resumes[:1], tfidf_corpus=resumes)
    second_chunk = analyze_job_resumes("Python data engineer", [requirement], resumes[1:2], tfidf_corpus=resumes)
    assert first_chunk[0]["lexical_similarity"] == whole[0]["lexical_similarity"]
    assert second_chunk[0]["lexical_similarity"] == whole[1]["lexical_similarity"]
    assert first_chunk[0]["vectorizer_config"]["corpus_fingerprint"] == second_chunk[0]["vectorizer_config"]["corpus_fingerprint"]


def test_semantic_provider_failure_keeps_tfidf_baseline():
    requirement = SimpleNamespace(
        id=uuid4(),
        text="Docker",
        kind=SimpleNamespace(value="required"),
        importance=1,
    )
    resume = ResumeMatchInput(
        resume_id="resume-1",
        application_id="application-1",
        extraction_id="extraction-1",
        cleaned_text="Experienced engineer with documented container deployment experience.",
        page_data=[
            {
                "page_number": 1,
                "text": "Experienced engineer with documented container deployment experience.",
            }
        ],
        extraction_status="completed",
        extraction_warnings=[],
        parser_version="test",
        cleaning_version="test",
    )

    class UnavailableProvider:
        provider = "ollama_local"
        model = "embeddinggemma"
        version = "digest"

        def embed(self, _texts: list[str]) -> list[list[float]]:
            raise ConnectionError("test provider offline")

    result = analyze_job_resumes(
        "Container engineer role",
        [requirement],
        [resume],
        embedding_provider=UnavailableProvider(),
        semantic_requested=True,
    )[0]
    assert result["analysis_status"] == "complete"
    assert "SEMANTIC_PROVIDER_UNAVAILABLE_TFIDF_FALLBACK" in result["warnings"]
    assert result["vectorizer_config"]["semantic_matching"]["status"] == "unavailable"
    assert result["vectorizer_config"]["matching_methods"] == [
        "tfidf_cosine",
        "canonical_skill_alias",
    ]


def test_analysis_api_persists_versioned_evidence_from_processed_resume(tmp_path, monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "matching-test-token")
    monkeypatch.setattr(settings, "ingestion_user_id", str(uuid4()))

    path = tmp_path / "processed.pdf"
    path.write_bytes(make_pdf("Skills: Python and PostgreSQL. Used Python to build data pipelines."))
    parsed = parse_document(path)
    cleaned = clean_text(parsed.text)

    client = TestClient(app)
    headers = {"Authorization": "Bearer matching-test-token"}
    job_body = {
        "title": "Data Engineer",
        "description": "Build and maintain Python data pipelines with PostgreSQL.",
        "created_by_id": str(uuid4()),
        "requirements": [
            {"text": "Python", "kind": "required", "importance": 4},
            {"text": "PostgreSQL", "kind": "required", "importance": 2},
            {"text": "Docker", "kind": "preferred", "importance": 1},
            {"text": "Able to collaborate across distributed groups", "kind": "preferred", "importance": 1},
        ],
    }
    job_response = client.post("/api/v1/jobs", headers=headers, json=job_body)
    assert job_response.status_code == 201, job_response.text
    job_id = UUID(job_response.json()["id"])
    assert client.post(
        f"/api/v1/jobs/{job_id}/matching-analyses?batch_size=101",
        headers=headers,
    ).status_code == 422

    candidate_id, resume_id, application_id = uuid4(), uuid4(), uuid4()
    with factory.begin() as session:
        session.add(Candidate(id=candidate_id))
        session.add(Resume(id=resume_id, candidate_id=candidate_id, storage_key="test.pdf", content_sha256="b" * 64, media_type="application/pdf", processing_status=TaskStatus.COMPLETED.value))
        session.add(Application(id=application_id, job_id=job_id, candidate_id=candidate_id))
        extraction = ResumeExtraction(
            resume_id=resume_id,
            extracted_text=parsed.text,
            cleaned_text=cleaned,
            page_data=[{"page_number": page.page_number, "text": page.text} for page in parsed.pages],
            parser_version=parsed.parser_version,
            cleaning_version="1.0.0",
            extraction_status=parsed.status,
            warnings=list(parsed.warnings),
        )
        session.add(extraction)
        session.flush()
        structured = normalize_resume(extraction.page_data, cleaned, page_count=len(extraction.page_data), parser_version=parsed.parser_version)
        session.add(StructuredResume(
            resume_id=resume_id, extraction_id=extraction.id,
            schema_version=structured["schema_version"], parser_name=structured["extraction_metadata"]["parser"],
            processing_status="completed", structured_data=structured,
        ))

    first_response = client.post(f"/api/v1/jobs/{job_id}/matching-analyses", headers=headers)
    assert first_response.status_code == 201, first_response.text
    first = first_response.json()
    assert first["analyzed_count"] == 1
    assert first["skipped_resume_count"] == 0
    result = first["analyses"][0]
    assert result["lexical_similarity"] > 0
    assert result["required_skill_coverage"] == 1.0
    assert result["preferred_skill_coverage"] == 0.0
    assert result["requirements_not_evaluable"] == 1
    assert result["requirements_blocked_sensitive"] == 0
    assert "overall_score" not in result
    assert result["interpretation"].startswith("Coverage measures explicit mentions")
    assert result["algorithm_version"] == "tfidf-cosine-v2"
    assert result["feature_version"] == "requirement-evidence-cdm-v2"
    assert result["job_schema_revision"] == 1
    assert result["resume_cdm_revision"] == 1
    assert result["sklearn_version"]
    assert result["matched_requirements"][0]["status"] == "matched"
    evidence = result["skill_evidence"]["python"][0]
    assert evidence["page_number"] == 1
    assert evidence["evidence_type"] == "skill_mentioned"

    persisted = client.get(f"/api/v1/jobs/{job_id}/match-analyses", headers=headers)
    assert persisted.status_code == 200
    assert persisted.json()["total"] == 1
    assert persisted.json()["analyses"][0]["input_fingerprint"] == result["input_fingerprint"]
    candidate_analysis = client.get(f"/api/v1/candidates/{candidate_id}/analysis", headers=headers)
    assert candidate_analysis.status_code == 200
    assert candidate_analysis.json()["analyses"][0]["resume_id"] == str(resume_id)

    second = client.post(f"/api/v1/jobs/{job_id}/matching-analyses", headers=headers).json()
    assert second["run_id"] != first["run_id"]
    assert second["analyses"][0]["input_fingerprint"] == result["input_fingerprint"]
    assert len(second["analyses"]) == 1
    with factory() as session:
        analyses = session.scalars(select(MatchAnalysis).where(MatchAnalysis.application_id == application_id)).all()
        assert len(analyses) == 2
        assert all(item.job_schema_revision == 1 and item.job_schema_id for item in analyses)
        assert all(item.resume_cdm_revision == 1 for item in analyses)
        schemas = session.scalars(select(JobMatchingSchema).where(JobMatchingSchema.job_id == job_id)).all()
        assert len(schemas) == 1
        assert any(not item["supported"] for item in schemas[0].schema_json["requirements"])
        snapshots = session.scalars(select(CDMSnapshot).where(CDMSnapshot.entity_type == "candidate_resume", CDMSnapshot.entity_id == str(resume_id))).all()
        assert len(snapshots) == 1

    # A run pins its TF-IDF applicant corpus. When another resume completes,
    # start another run so scores use one consistent vocabulary and IDF.
    later_candidate_id, later_resume_id = uuid4(), uuid4()
    with factory.begin() as session:
        session.add(Candidate(id=later_candidate_id))
        session.add(
            Resume(
                id=later_resume_id,
                candidate_id=later_candidate_id,
                storage_key="later-test.pdf",
                content_sha256="d" * 64,
                media_type="application/pdf",
                processing_status=TaskStatus.COMPLETED.value,
            )
        )
        session.add(Application(id=uuid4(), job_id=job_id, candidate_id=later_candidate_id))
        later_extraction = ResumeExtraction(
            resume_id=later_resume_id,
            extracted_text="Python platform engineer",
            cleaned_text="Python platform engineer",
            page_data=[{"page_number": 1, "text": "Python platform engineer"}],
            parser_version="test",
            cleaning_version="test",
            extraction_status="completed",
        )
        session.add(later_extraction)
        session.flush()
        later_structured = normalize_resume(
            later_extraction.page_data, later_extraction.cleaned_text
        )
        session.add(
            StructuredResume(
                resume_id=later_resume_id,
                extraction_id=later_extraction.id,
                schema_version=later_structured["schema_version"],
                parser_name=later_structured["extraction_metadata"]["parser"],
                processing_status="completed",
                structured_data=later_structured,
            )
        )

    continuation = client.post(
        f"/api/v1/jobs/{job_id}/matching-analyses?run_id={first['run_id']}&batch_size=1",
        headers=headers,
    )
    assert continuation.status_code == 409, continuation.text
    assert continuation.json()["detail"]["code"] == "ANALYSIS_CORPUS_CHANGED"
    expanded = client.post(
        f"/api/v1/jobs/{job_id}/matching-analyses?batch_size=1", headers=headers
    )
    assert expanded.status_code == 201, expanded.text
    assert expanded.json()["analyzed_count"] == 1
    assert expanded.json()["eligible_resume_count"] == 2
    first_chunk = expanded.json()["analyses"][0]
    remaining = client.post(
        f"/api/v1/jobs/{job_id}/matching-analyses?run_id={expanded.json()['run_id']}&batch_size=1",
        headers=headers,
    )
    assert remaining.status_code == 201, remaining.text
    assert remaining.json()["analyzed_count"] == 1
    assert first_chunk["vectorizer_config"]["corpus_fingerprint"] == remaining.json()["analyses"][0]["vectorizer_config"]["corpus_fingerprint"]

    combined_fallback = client.post(
        f"/api/v1/jobs/{job_id}/matching-analyses?method=combined",
        headers=headers,
    )
    assert combined_fallback.status_code == 201, combined_fallback.text
    assert combined_fallback.json()["matching_method"] == "combined"
    assert combined_fallback.json()["analyzed_count"] == 2
    assert all(
        "SEMANTIC_PROVIDER_UNAVAILABLE_TFIDF_FALLBACK" in item["warnings"]
        for item in combined_fallback.json()["analyses"]
    )
    with factory() as session:
        stored = session.scalar(
            select(MatchAnalysis)
            .where(MatchAnalysis.run_id == UUID(combined_fallback.json()["run_id"]))
            .limit(1)
        )
        assert stored.vectorizer_config["semantic_matching"]["status"] == "unavailable"
        assert stored.vectorizer_config["matching_methods"] == [
            "tfidf_cosine",
            "canonical_skill_alias",
        ]
    engine.dispose()


def test_matching_endpoints_require_authentication():
    response = TestClient(app).post(f"/api/v1/jobs/{uuid4()}/matching-analyses")
    assert response.status_code == 401

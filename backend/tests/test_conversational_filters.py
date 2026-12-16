import json
import sys
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import routes
from app.core.config import settings
from app.db.base import Base
from app.ingestion.parser import DocumentParseError, parse_document
from app.ingestion.structurer import normalize_resume
from app.main import app
from app.matching.skills import SKILL_TAXONOMY
from app.models.entities import Application, Candidate, Resume, ResumeExtraction, StructuredResume, TaskStatus
from app.services.conversational_filters import FilterCriteria, InterpretRequest, _call_llm, _strict_json_schema, interpret_filters
from app.matching.baseline import tfidf_similarities


def test_resume_structuring_preserves_sections_and_page_evidence():
    result = normalize_resume([{
        "page_number": 2,
        "text": "Skills\nPython\nInternships\nBackend Intern at Example\nProjects\nBuilt a data tool",
    }], parser_version="test-parser")

    assert result["schema_version"] == "resumeai-resume-v1"
    assert result["candidate_id"] is None
    assert result["personal_information"] is None
    assert result["internships"][0]["page_number"] == 2
    assert result["projects"][0]["text"] == "Built a data tool"
    assert result["skills"][0]["canonical_name"] == "python"
    empty = normalize_resume([], page_count=0)
    assert empty["skills"] == [] and empty["work_experience"] == []
    assert empty["extraction_metadata"]["page_count"] == 0


def test_resume_structuring_maps_all_experience_headings_to_cdm_key():
    result = normalize_resume(
        [{
            "page_number": 1,
            "text": (
                "Experience\nBuilt Python services\n"
                "Work History\nMaintained SQL pipelines\n"
                "Professional Experience\nLed cloud migration\n"
                "Employment\nReviewed technical designs"
            ),
        }]
    )

    assert [item["text"] for item in result["work_experience"]] == [
        "Built Python services",
        "Maintained SQL pipelines",
        "Led cloud migration",
        "Reviewed technical designs",
    ]
    assert result["evidence"]


def test_liteparse_ocria_adapter_maps_native_pages_without_remote_processing(tmp_path, monkeypatch):
    path = tmp_path / "scanned.pdf"
    path.write_bytes(b"%PDF-1.7\nsynthetic")

    class FakePDFPage:
        def __init__(self, text):
            self.text = text

        def extract_text(self):
            return self.text

    class FakePDFReader:
        is_encrypted = False
        pages = [
            FakePDFPage("Experienced Python engineer with a long digitally extracted work history."),
            FakePDFPage(""),
        ]

        def __init__(self, _path, strict=True):
            self.strict = strict

    class FakeLiteParse:
        def __init__(self, **options):
            assert options["ocr_backend"] == "ocria-nano"
            assert options["extract_images"] is False
            assert options["target_pages"] == "2"

        def parse(self, source):
            assert source == str(path)
            return SimpleNamespace(
                text="Skills\nPython OCR evidence",
                pages=[SimpleNamespace(page_num=2, text_items=[SimpleNamespace(text="Skills"), SimpleNamespace(text="Python OCR evidence")])],
                page_errors=[],
            )

    monkeypatch.setattr(settings, "resume_ocr_backend", "ocria-nano")
    from app.ocr import ocr_extraction
    monkeypatch.setattr(ocr_extraction, "PdfReader", FakePDFReader)
    monkeypatch.setattr(
        ocr_extraction,
        "_run_ocr_with_timeout",
        lambda source, numbers: (
            ocr_extraction.OCRiaNanoProvider().extract_pages(source, numbers),
            {"duration_ms": 1, "cpu_time_seconds_delta": 0.0, "rss_bytes_delta": 0},
        ),
    )
    monkeypatch.setitem(sys.modules, "liteparse", SimpleNamespace(LiteParse=FakeLiteParse))
    parsed = parse_document(path)
    assert parsed.status == "completed"
    assert [page.page_number for page in parsed.pages] == [1, 2]
    assert parsed.pages[0].extraction_provider == "pypdf"
    assert parsed.pages[1].extraction_provider == "liteparse:ocria-nano"
    assert "Python OCR evidence" in parsed.pages[1].text
    assert parsed.extraction_metadata["ocr_pages"] == [2]


def test_ocria_is_not_invoked_for_digital_pdf_pages(tmp_path, monkeypatch):
    path = tmp_path / "digital.pdf"
    path.write_bytes(b"%PDF-1.7\nsynthetic")

    class FakePDFPage:
        def extract_text(self):
            return "Experienced Python engineer with a long digitally extracted work history."

    class FakePDFReader:
        is_encrypted = False
        pages = [FakePDFPage()]

        def __init__(self, _path, strict=True):
            self.strict = strict

    monkeypatch.setattr(settings, "resume_ocr_backend", "ocria-nano")
    from app.ocr import ocr_extraction
    monkeypatch.setattr(ocr_extraction, "PdfReader", FakePDFReader)
    monkeypatch.setattr(
        ocr_extraction,
        "_run_ocr_with_timeout",
        lambda source, numbers: (
            ocr_extraction.OCRiaNanoProvider().extract_pages(source, numbers),
            {},
        ),
    )
    monkeypatch.setitem(sys.modules, "liteparse", None)
    parsed = parse_document(path)
    assert parsed.pages[0].extraction_provider == "pypdf"
    assert parsed.extraction_metadata["ocr_pages"] == []


def test_low_text_page_fails_clearly_when_liteparse_is_missing(tmp_path, monkeypatch):
    path = tmp_path / "scanned.pdf"
    path.write_bytes(b"%PDF-1.7\nsynthetic")

    class FakePDFPage:
        def extract_text(self):
            return ""

    class FakePDFReader:
        is_encrypted = False
        pages = [FakePDFPage()]

        def __init__(self, _path, strict=True):
            self.strict = strict

    monkeypatch.setattr(settings, "resume_ocr_backend", "ocria-nano")
    from app.ocr import ocr_extraction
    monkeypatch.setattr(ocr_extraction, "PdfReader", FakePDFReader)
    monkeypatch.setattr(
        ocr_extraction,
        "_run_ocr_with_timeout",
        lambda _source, _numbers: _raise_missing_ocr_model(),
    )
    monkeypatch.setitem(sys.modules, "liteparse", None)
    try:
        parse_document(path)
    except Exception as exc:
        assert getattr(exc, "code", None) == "OCR_MODEL_UNAVAILABLE"
    else:
        raise AssertionError("a scanned PDF must not be reported as OCR-complete without LiteParse")


def _raise_missing_ocr_model():
    raise DocumentParseError("OCR_MODEL_UNAVAILABLE", "OCR model is unavailable")


def test_interpreter_clarifies_unsupported_skills_and_guards_sensitive_history(monkeypatch):
    unsupported = interpret_filters(str(uuid4()), InterpretRequest(message="Find machine learning candidates"))
    assert unsupported["ready_to_apply"] is False
    assert unsupported["filters"]["required_skills"] == []
    assert "machine learning" in unsupported["filters"]["unresolved_terms"]
    assert unsupported["filters"]["clarification_questions"]
    clarified = interpret_filters(unsupported["filters"]["job_id"], InterpretRequest(
        message="I meant PyTorch instead",
        current_filters=FilterCriteria.model_validate(unsupported["filters"]),
    ))
    assert clarified["ready_to_apply"] is True
    assert clarified["filters"]["required_skills"] == ["pytorch"]
    assert clarified["filters"]["unresolved_terms"] == []

    monkeypatch.setattr(settings, "llm_base_url", "https://llm.example/v1")
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    monkeypatch.setattr(settings, "llm_model", "test-model")
    monkeypatch.setattr("app.services.conversational_filters._call_llm", lambda *_: (_ for _ in ()).throw(AssertionError("must not call LLM")))
    guarded = interpret_filters(str(uuid4()), InterpretRequest(
        message="Find Python candidates",
        history=[{"role": "user", "content": "Only show women"}],
    ))
    assert guarded["provider"] == "policy_guard"
    assert guarded["ready_to_apply"] is False
    assert guarded["filters"]["required_skills"] == []


def test_strict_schema_and_followup_update_are_validated():
    schema = _strict_json_schema(FilterCriteria.model_json_schema())
    assert set(schema["required"]) == set(schema["properties"])
    nested = schema["$defs"]["ExperienceConditions"]
    assert set(nested["required"]) == set(nested["properties"])
    assert FilterCriteria.model_validate({"job_id": str(uuid4()), "evidence_conditions": ["projects"]}).evidence_conditions == ["projects"]

    job_id = str(uuid4())
    initial = interpret_filters(job_id, InterpretRequest(message="Find Python candidates"))["filters"]
    updated = interpret_filters(job_id, InterpretRequest(
        message="Also include a projects section and sort by required skill coverage",
        history=[{"role": "user", "content": "Find Python candidates"}],
        current_filters=FilterCriteria.model_validate(initial),
    ))["filters"]
    assert updated["required_skills"] == ["python"]
    assert updated["evidence_conditions"] == ["projects"]
    assert updated["sorting"][0]["field"] == "required_skill_coverage"

    mixed = interpret_filters(job_id, InterpretRequest(message="Find Python candidates with relevant projects and at least 3 years of experience"))
    assert mixed["ready_to_apply"] is True
    assert mixed["filters"]["required_skills"] == ["python"]
    assert mixed["filters"]["project_conditions"]
    assert mixed["filters"]["experience_conditions"]["minimum_years"] == 3
    assert mixed["filters"]["manual_review_notes"]

    candidates = ["Python services with PostgreSQL" if index % 2 == 0 else "Watercolor illustration" for index in range(300)]
    assert len(tfidf_similarities("Python PostgreSQL", candidates).scores) == 300


def test_llm_malformed_response_uses_safe_local_fallback(monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "https://llm.example/v1")
    monkeypatch.setattr(settings, "llm_api_key", "test-key")
    monkeypatch.setattr(settings, "llm_model", "test-model")
    monkeypatch.setattr("app.services.conversational_filters._call_llm", lambda *_: {"unexpected": "shape"})
    result = interpret_filters(str(uuid4()), InterpretRequest(message="Find Python candidates"))
    assert result["provider"] == "deterministic_fallback"
    assert result["ready_to_apply"] is False
    assert result["filters"]["required_skills"] == ["python"]


def test_llm_request_contains_no_resume_document_content(monkeypatch):
    monkeypatch.setattr(settings, "llm_base_url", "https://llm.example/v1")
    monkeypatch.setattr(settings, "llm_api_key", "backend-only-secret")
    monkeypatch.setattr(settings, "llm_model", "synthetic-model")
    sent = {}
    job_id = str(uuid4())

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit):
            return json.dumps({"choices": [{"message": {"content": json.dumps({"job_id": job_id, "required_skills": ["python"]})}}]}).encode()

    def fake_urlopen(request, timeout):
        sent["body"] = json.loads(request.data)
        sent["authorization"] = request.get_header("Authorization")
        sent["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr("app.services.conversational_filters.urllib.request.urlopen", fake_urlopen)
    result = _call_llm(job_id, InterpretRequest(message="Find Python candidates"))
    serialized = json.dumps(sent["body"])
    assert result["required_skills"] == ["python"]
    assert "Find Python candidates" in serialized
    assert "SECRET_RESUME_TEXT" not in serialized
    assert sent["authorization"] == "Bearer backend-only-secret"
    assert sent["timeout"] == settings.llm_request_timeout_seconds
    assert set(sent["body"]["response_format"]["json_schema"]["schema"]["required"]) == set(sent["body"]["response_format"]["json_schema"]["schema"]["properties"])


def test_conversational_filter_api_runs_existing_matcher_and_persists_evidence(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "assistant-test-token")
    actor_id = uuid4()
    monkeypatch.setattr(settings, "ingestion_user_id", str(actor_id))
    headers = {"Authorization": "Bearer assistant-test-token"}
    client = TestClient(app)

    created = client.post("/api/v1/jobs", headers=headers, json={
        "title": "Python Engineer", "description": "Build Python services", "requirements": [],
    })
    assert created.status_code == 201, created.text
    job_id = UUID(created.json()["id"])
    candidate_id, resume_id = uuid4(), uuid4()
    with factory.begin() as session:
        session.add(Candidate(id=candidate_id, display_name="Synthetic Candidate"))
        session.add(Resume(
            id=resume_id, candidate_id=candidate_id, storage_key="synthetic.pdf",
            content_sha256="d" * 64, media_type="application/pdf",
            original_filename="synthetic.pdf", processing_status=TaskStatus.COMPLETED.value,
        ))
        session.add(Application(job_id=job_id, candidate_id=candidate_id))
        session.add(ResumeExtraction(
            resume_id=resume_id,
            extracted_text="Skills\nPython\nExperience\nBuilt Python services",
            cleaned_text="Skills\nPython\nExperience\nBuilt Python services",
            page_data=[{"page_number": 1, "text": "Skills\nPython\nExperience\nBuilt Python services"}],
            parser_version="synthetic-parser", cleaning_version="1.0.0",
            extraction_status="completed", warnings=[],
        ))
        session.flush()
        extraction = session.query(ResumeExtraction).filter_by(resume_id=resume_id).one()
        session.add(StructuredResume(
            resume_id=resume_id, extraction_id=extraction.id, schema_version="resumeai-resume-v1",
            parser_name="test-parser", processing_status="completed", project_evidence_count=1,
            structured_data={"projects": [{"text": "Built a data application", "page_number": 1}]},
        ))

    draft = client.post(f"/api/v1/jobs/{job_id}/conversational-filters/interpret", headers=headers, json={"message": "Find Python candidates"})
    assert draft.status_code == 200, draft.text
    assert draft.json()["filters"]["required_skills"] == ["python"]
    assert draft.json()["ready_to_apply"] is True

    followup = client.post(f"/api/v1/jobs/{job_id}/conversational-filters/interpret", headers=headers, json={
        "message": "Also include a projects section and sort by required skill coverage",
        "history": [{"role": "user", "content": "Find Python candidates"}],
        "current_filters": draft.json()["filters"],
    })
    assert followup.status_code == 200, followup.text
    assert followup.json()["filters"]["evidence_conditions"] == ["projects"]

    applied = client.post(f"/api/v1/jobs/{job_id}/conversational-filters/apply", headers=headers, json=followup.json()["filters"])
    assert applied.status_code == 200, applied.text
    result = applied.json()
    assert result["analyzed_count"] == 1
    assert result["results"]["total"] == 1
    analysis = result["results"]["items"][0]["analysis"]
    assert analysis["required_skill_coverage"] == 1
    assert analysis["skill_evidence"]["python"][0]["page_number"] == 1
    assert "overall_score" not in analysis
    assert SKILL_TAXONOMY["python"] == ("python",)
    engine.dispose()

from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import routes
from app.core.config import settings
from app.db.base import Base
from app.main import app
from app.models.entities import ModelFeatureSetting, ModelInstallTask, ModelTestRun
from app.model_manager.providers import model_provider


def make_client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "model-recruiter-token")
    monkeypatch.setattr(settings, "ingestion_user_id", str(uuid4()))
    monkeypatch.setattr(settings, "model_admin_api_token", "model-admin-secret")
    return engine, factory, TestClient(app), {
        "Authorization": "Bearer model-recruiter-token",
        "X-Model-Admin-Token": "model-admin-secret",
    }


def test_model_catalog_requires_recruiter_auth_and_reports_backend_entries(monkeypatch):
    engine, _factory, client, headers = make_client(monkeypatch)
    monkeypatch.setattr(routes, "get_model_catalog", lambda _session: [
        {"model_id": "resumeai:tfidf-baseline", "installed": True},
        {"model_id": "gemma3:1b", "installed": False},
        {"model_id": "embeddinggemma", "installed": False, "features": ["semantic_matching"]},
    ])
    assert client.get("/api/v1/models").status_code == 401
    response = client.get("/api/v1/models", headers=headers)
    assert response.status_code == 200
    assert response.json()["count"] == 5
    assert any(
        model["model_id"] == "embeddinggemma"
        and model["features"] == ["semantic_matching"]
        for model in response.json()["items"]
    )
    assert response.json()["items"][0]["model_id"] == "resumeai:tfidf-baseline"
    engine.dispose()


def test_embedding_model_test_uses_synthetic_input_and_reports_dimensions(monkeypatch):
    engine, _factory, client, headers = make_client(monkeypatch)
    monkeypatch.setattr(
        routes,
        "ollama_snapshot",
        lambda: {
            "status": "healthy",
            "installed": {"embeddinggemma": {"digest": "synthetic-digest"}},
        },
    )

    from app.matching.embeddings import OllamaEmbeddingProvider

    monkeypatch.setattr(OllamaEmbeddingProvider, "embed", lambda _self, texts: [[0.1, 0.2, 0.3] for _ in texts])
    response = client.post(
        "/api/v1/models/embeddinggemma/test",
        headers=headers,
        json={"feature": "semantic_matching"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "passed"
    assert response.json()["result_summary"]["embedding_dimensions"] == 3
    assert response.json()["result_summary"]["test_input"] == "synthetic_only"
    engine.dispose()


def test_synthetic_evaluation_report_requires_recruiter_auth(monkeypatch):
    engine, _factory, client, headers = make_client(monkeypatch)
    assert client.get("/api/v1/evaluation/latest").status_code == 401
    response = client.get("/api/v1/evaluation/latest", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["dataset_id"] == "resumeai-synthetic-v2"
    assert "synthetic-only" in response.json()["scope"].lower()
    engine.dispose()


def test_ocr_health_is_available_when_ollama_is_not_checked(monkeypatch):
    engine, _factory, client, headers = make_client(monkeypatch)
    response = client.get("/api/v1/ocr/health", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["status"] in {"healthy", "degraded"}
    assert response.json()["selected_provider"] in {"legacy", "ocria-nano"}
    assert "ram_available_bytes" in response.json()
    engine.dispose()


def test_ocr_management_requires_recruiter_and_admin_and_requires_download_confirmation(monkeypatch):
    engine, _factory, client, headers = make_client(monkeypatch)
    monkeypatch.setattr(routes, "ocr_model_status", lambda: {
        "model_id": "liteparse:ocria-nano", "installed": False,
        "verified": False, "package_installed": True, "status": "not_installed",
    })
    monkeypatch.setattr(routes, "run_ocr_model_install", lambda _task_id: None)
    assert client.get("/api/v1/ocr/models/status").status_code == 401
    no_admin = client.post(
        "/api/v1/ocr/models/install",
        headers={"Authorization": headers["Authorization"]},
        json={"confirmed": True},
    )
    assert no_admin.status_code == 403
    missing_confirmation = client.post("/api/v1/ocr/models/install", headers=headers, json={"confirmed": False})
    assert missing_confirmation.status_code == 400
    installed = client.post("/api/v1/ocr/models/install", headers=headers, json={"confirmed": True})
    assert installed.status_code == 202, installed.text
    assert installed.json()["model_id"] == "liteparse:ocria-nano"
    engine.dispose()


def test_ocr_provider_selection_persists_for_the_separate_worker(monkeypatch):
    engine, factory, client, headers = make_client(monkeypatch)
    response = client.post("/api/v1/ocr/providers/select", headers=headers, json={"provider": "legacy"})
    assert response.status_code == 200, response.text
    assert client.get("/api/v1/ocr/providers", headers=headers).json()["selected_provider"] == "legacy"
    with factory() as session:
        setting = session.get(ModelFeatureSetting, "resume_ocr")
        assert setting is not None
        assert setting.model_id == "legacy"
        assert setting.configuration["backend"] == "legacy"
    engine.dispose()


def test_model_install_requires_admin_and_persists_real_task_updates(monkeypatch):
    engine, factory, client, headers = make_client(monkeypatch)
    monkeypatch.setattr(routes, "ollama_snapshot", lambda: {"status": "healthy", "installed": {}, "version": "test", "running": [], "running_status": "available", "error": None})

    def fake_pull(task_id, model_id):
        with factory.begin() as session:
            task = session.get(ModelInstallTask, task_id)
            task.status = "completed"
            task.progress_percent = 100.0
            task.downloaded_bytes = 806_000_000
            task.total_bytes = 806_000_000
            task.message = f"Pulled {model_id}"

    monkeypatch.setattr(routes, "pull_model_task", fake_pull)
    no_admin = client.post("/api/v1/models/install", headers={"Authorization": headers["Authorization"]}, json={"model_id": "gemma3:1b"})
    assert no_admin.status_code == 403
    installed = client.post("/api/v1/models/install", headers=headers, json={"model_id": "gemma3:1b"})
    assert installed.status_code == 202, installed.text
    task_id = installed.json()["task_id"]
    task = client.get(f"/api/v1/models/install/{task_id}", headers=headers)
    assert task.status_code == 200
    assert task.json()["status"] == "completed"
    assert task.json()["progress_percent"] == 100
    assert task.json()["downloaded_bytes"] == 806_000_000
    engine.dispose()


def test_model_install_blocks_when_ollama_store_lacks_headroom(monkeypatch):
    engine, _factory, client, headers = make_client(monkeypatch)
    monkeypatch.setattr(routes, "ollama_snapshot", lambda: {"status": "healthy", "installed": {}, "version": "test", "running": [], "running_status": "available", "error": None})
    monkeypatch.setattr(routes, "model_store_disk_available", lambda: 100)
    response = client.post("/api/v1/models/install", headers=headers, json={"model_id": "gemma3:1b"})
    assert response.status_code == 507
    assert response.json()["detail"]["code"] == "INSUFFICIENT_MODEL_STORAGE"
    engine.dispose()


def test_provider_adapter_routes_ollama_models_and_rejects_non_installable_baseline():
    adapter = model_provider("gemma3:1b")
    assert adapter.provider_id == "ollama"
    try:
        model_provider("resumeai:tfidf-baseline")
    except ValueError as error:
        assert "provider adapter" in str(error)
    else:
        raise AssertionError("The bundled matching baseline must not be presented as a downloadable model")


def test_local_model_requires_test_before_activation_and_can_be_disabled(monkeypatch):
    engine, factory, client, headers = make_client(monkeypatch)
    monkeypatch.setattr(routes, "ollama_snapshot", lambda: {"status": "healthy", "installed": {"gemma3:1b": {"size": 806_000_000}}, "version": "test", "running": [], "running_status": "available", "error": None})
    monkeypatch.setattr(routes, "hardware_snapshot", lambda _snapshot=None: {"ram_available_bytes": 8_000_000_000})
    enabled_early = client.post("/api/v1/models/gemma3:1b/enable", headers=headers, json={"feature": "recruiter_chat"})
    assert enabled_early.status_code == 409

    with factory.begin() as session:
        session.add(ModelTestRun(model_id="gemma3:1b", feature="recruiter_chat", status="passed", execution_duration_ms=300, output_valid=True, result_summary={"synthetic": True}))
    enabled = client.post("/api/v1/models/gemma3:1b/enable", headers=headers, json={"feature": "recruiter_chat"})
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["enabled"] is True
    with factory() as session:
        binding = session.get(ModelFeatureSetting, "recruiter_chat")
        assert binding.model_id == "gemma3:1b" and binding.enabled

    disabled = client.post("/api/v1/models/gemma3:1b/disable", headers=headers, json={"feature": "recruiter_chat"})
    assert disabled.status_code == 200
    baseline = client.post("/api/v1/models/resumeai:tfidf-baseline/disable", headers=headers, json={"feature": "recruiter_chat"})
    assert baseline.status_code == 409
    engine.dispose()


def test_model_configuration_is_validated_and_stored(monkeypatch):
    engine, factory, client, headers = make_client(monkeypatch)
    with factory.begin() as session:
        session.add(ModelFeatureSetting(feature="recruiter_chat", model_id="gemma3:1b", enabled=True, configuration={}))
    invalid = client.patch("/api/v1/models/gemma3:1b/configuration", headers=headers, json={"feature": "recruiter_chat", "temperature": 8})
    assert invalid.status_code == 422
    valid = client.patch("/api/v1/models/gemma3:1b/configuration", headers=headers, json={"feature": "recruiter_chat", "context_length": 4096, "temperature": 0.2, "timeout_seconds": 40, "keep_alive_seconds": 120})
    assert valid.status_code == 200, valid.text
    assert valid.json()["configuration"]["temperature"] == 0.2
    assert valid.json()["configuration"]["context_length"] == 4096
    engine.dispose()


def test_model_removal_requires_inactive_model_and_admin(monkeypatch):
    engine, factory, client, headers = make_client(monkeypatch)
    monkeypatch.setattr(routes, "ollama_snapshot", lambda: {"status": "healthy", "installed": {"gemma3:1b": {"size": 806_000_000}}, "version": "test", "running": [], "running_status": "available", "error": None})
    removed = []
    monkeypatch.setattr(routes, "remove_ollama_model", lambda model_id: removed.append(model_id))
    with factory.begin() as session:
        session.add(ModelFeatureSetting(feature="recruiter_chat", model_id="gemma3:1b", enabled=True, configuration={}))

    blocked = client.delete("/api/v1/models/gemma3:1b", headers=headers)
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "MODEL_ACTIVE"
    assert not removed

    with factory.begin() as session:
        session.get(ModelFeatureSetting, "recruiter_chat").enabled = False
    unauthorized = client.delete("/api/v1/models/gemma3:1b", headers={"Authorization": headers["Authorization"]})
    assert unauthorized.status_code == 403
    assert not removed

    response = client.delete("/api/v1/models/gemma3:1b", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json() == {"model_id": "gemma3:1b", "removed": True}
    assert removed == ["gemma3:1b"]
    engine.dispose()


def test_model_test_uses_synthetic_filter_request_and_records_measured_latency(monkeypatch):
    engine, factory, client, headers = make_client(monkeypatch)
    monkeypatch.setattr(routes, "ollama_snapshot", lambda: {"status": "healthy", "installed": {"gemma3:1b": {"size": 806_000_000}}, "version": "test", "running": [], "running_status": "available", "error": None})
    captured = {}

    def fake_interpret(job_id, payload, configuration):
        captured["message"] = payload.message
        captured["configuration"] = configuration
        return {"provider": "ollama_local", "filters": {"job_id": job_id, "required_skills": ["python"], "preferred_skills": [], "clarification_questions": []}}

    monkeypatch.setattr(routes, "interpret_filters", fake_interpret)
    response = client.post("/api/v1/models/gemma3:1b/test", headers=headers, json={"feature": "recruiter_chat"})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "passed"
    assert response.json()["output_valid"] is True
    assert response.json()["execution_duration_ms"] >= 0
    assert captured["message"] == "Find candidates who mention Python and SQL."
    assert captured["configuration"]["model"] == "gemma3:1b"
    with factory() as session:
        run = session.query(ModelTestRun).one()
        assert run.status == "passed" and run.result_summary["required_skills"] == ["python"]
    engine.dispose()

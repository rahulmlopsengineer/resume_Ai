import pytest
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import routes
from app.core.config import settings
from app.db.base import Base
from app.main import app


from app.llm import client as llm_client
from app.llm import service as llm_service
from app.model_manager.resource_manager import ModelScheduler, ResourceBusy


def test_scheduler_limits_requests_and_blocks_unload_while_active():
    scheduler = ModelScheduler()
    with scheduler.request("gemma3:1b", maximum=1):
        assert scheduler.snapshot()["active_requests"] == 1
        with pytest.raises(ResourceBusy, match="concurrent request limit"):
            with scheduler.request("gemma3:1b", maximum=1):
                pass
        with pytest.raises(ResourceBusy, match="cannot be unloaded"):
            with scheduler.lifecycle("gemma3:1b"):
                pass
    assert scheduler.snapshot()["active_requests"] == 0
    assert scheduler.snapshot()["last_inference_model"] == "gemma3:1b"


def test_scheduler_refuses_switching_resident_models():
    scheduler = ModelScheduler()
    with scheduler.request("gemma3:1b"):
        pass
    with pytest.raises(ResourceBusy, match="Unload it"):
        with scheduler.request("gemma3:4b"):
            pass
    with scheduler.lifecycle("gemma3:1b"):
        scheduler.mark_loaded(None)
    with scheduler.request("gemma3:4b"):
        assert scheduler.snapshot()["loaded_model"] == "gemma3:4b"


def test_llm_service_uses_valid_response_and_records_real_elapsed_time(monkeypatch):
    scheduler = ModelScheduler()
    monkeypatch.setattr(llm_service, "scheduler", scheduler)
    captured = {}

    def fake_post(base_url, path, payload, timeout):
        captured.update(base_url=base_url, path=path, payload=payload, timeout=timeout)
        return {
            "message": {"content": "Local response"},
            "eval_count": 4,
            "prompt_eval_count": 9,
            "done_reason": "stop",
        }

    monkeypatch.setattr(llm_service, "post_json", fake_post)
    result = llm_service.generate(
        "gemma3:1b",
        "http://127.0.0.1:11434",
        "Explain Python",
        timeout=12,
        job_context={"job_title": "Engineer"},
    )
    assert result["response"] == "Local response"
    assert result["generated_tokens"] == 4
    assert captured["timeout"] == 12
    assert captured["payload"]["messages"][-1]["content"] == "Explain Python"
    assert "Engineer" in captured["payload"]["messages"][1]["content"]
    assert scheduler.snapshot()["active_requests"] == 0
    assert scheduler.snapshot()["last_inference_duration_ms"] is not None


def test_streaming_output_is_provider_backed_and_releases_request(monkeypatch):
    scheduler = ModelScheduler()
    monkeypatch.setattr(llm_service, "scheduler", scheduler)
    monkeypatch.setattr(
        llm_client,
        "stream_json",
        lambda *args: iter(
            [
                {"message": {"content": "hello"}},
                {"message": {"content": " world"}, "done": True, "eval_count": 2},
            ]
        ),
    )
    events = list(llm_service.stream_generate("gemma3:1b", "http://ollama", "hello"))
    assert events == [
        {"type": "token", "text": "hello"},
        {"type": "token", "text": " world"},
        {
            "type": "done",
            "done_reason": None,
            "prompt_tokens": None,
            "generated_tokens": 2,
        },
    ]
    assert scheduler.snapshot()["active_requests"] == 0


def make_runtime_client(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "runtime-test-token")
    monkeypatch.setattr(settings, "ingestion_user_id", str(uuid4()))
    return engine, TestClient(app), {"Authorization": "Bearer runtime-test-token"}


def test_llm_health_reports_service_unavailable_without_external_call(monkeypatch):
    engine, client, headers = make_runtime_client(monkeypatch)
    monkeypatch.setattr(
        routes,
        "ollama_snapshot",
        lambda: {
            "status": "unavailable",
            "installed": {},
            "running": None,
            "version": None,
            "error": "URLError",
        },
    )
    response = client.get("/api/v1/llm/health", headers=headers)
    assert response.status_code == 200
    assert response.json()["service_status"] == "unavailable"
    assert response.json()["error"]
    assert client.get("/api/v1/llm/health").status_code == 401
    engine.dispose()


def test_llm_generate_rejects_non_catalog_model_before_inference(monkeypatch):
    engine, client, headers = make_runtime_client(monkeypatch)
    response = client.post(
        "/api/v1/llm/generate",
        headers=headers,
        json={"model_id": "user-supplied-model", "prompt": "hello"},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "MODEL_NOT_CONFIGURED"
    engine.dispose()


def test_llm_generate_explains_missing_model_without_downloading(monkeypatch):
    engine, client, headers = make_runtime_client(monkeypatch)
    monkeypatch.setattr(
        routes,
        "ollama_snapshot",
        lambda: {
            "status": "healthy",
            "installed": {},
            "running": [],
            "version": "test",
            "running_status": "available",
            "error": None,
        },
    )
    response = client.post(
        "/api/v1/llm/generate",
        headers=headers,
        json={"model_id": "gemma3:1b", "prompt": "hello"},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "MODEL_NOT_INSTALLED"
    engine.dispose()

from __future__ import annotations

import json
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import pytest
from app.ai.providers import groq_provider
from app.ai.security import decrypt_secret, encrypt_secret, mask_api_key, sanitize_error_message
from app.api import routes
from app.core.config import settings
from app.db.base import Base
from app.main import app
from app.models.entities import AIProviderConfig


def make_client(monkeypatch):
    from app import main as app_main

    app_main._rate_windows.clear()
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(routes, "SessionLocal", factory)
    monkeypatch.setattr(settings, "ingestion_api_token", "ai-provider-test-token")
    monkeypatch.setattr(settings, "ingestion_user_id", str(uuid4()))
    monkeypatch.setattr(settings, "groq_api_key", "")
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(settings, "llm_base_url", "")
    monkeypatch.setattr(settings, "llm_model", "")
    monkeypatch.setattr(settings, "deployment_mode", "local")
    return engine, factory, TestClient(app), {
        "Authorization": "Bearer ai-provider-test-token"
    }


def teardown_module():
    from app import main as app_main

    app_main._rate_windows.clear()


def test_credential_encryption_roundtrip_and_masking(monkeypatch):
    monkeypatch.setattr(settings, "ai_credentials_secret", "unit-test-secret-32-chars-minimum")
    monkeypatch.setattr(settings, "ai_credentials_previous_secrets", "")
    secret = "gsk_test_1234567890abcdef"
    cipher = encrypt_secret(secret)
    assert cipher.startswith("v2:")
    assert secret not in cipher
    assert decrypt_secret(cipher) == secret
    assert mask_api_key(secret) == "gsk_••••cdef"
    assert sanitize_error_message(f"Error with {secret}") == "Error with [redacted]"

    # Tampering detection (GCM authentication tag)
    parts = cipher.split(":")
    tampered = f"{parts[0]}:{parts[1]}:{parts[2][:-4]}AAAA"
    with pytest.raises(ValueError, match="integrity|Corrupted"):
        decrypt_secret(tampered)

    # Invalid ciphertext formats
    with pytest.raises(ValueError):
        decrypt_secret("not-a-valid-envelope")
    with pytest.raises(ValueError):
        decrypt_secret("v1:legacy")

    # Wrong key fails without previous secrets
    monkeypatch.setattr(settings, "ai_credentials_secret", "rotated-new-secret-32-chars-long")
    with pytest.raises(ValueError, match="integrity"):
        decrypt_secret(cipher)

    # Key rotation succeeds when previous secret is configured
    monkeypatch.setattr(settings, "ai_credentials_previous_secrets", "unit-test-secret-32-chars-minimum")
    assert decrypt_secret(cipher) == secret

    # Missing/placeholder secret in production is refused
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "ai_credentials_secret", "replace-with-a-random-32-character-secret")
    with pytest.raises(ValueError, match="AI_CREDENTIALS_SECRET"):
        encrypt_secret(secret)


def test_default_provider_is_demo_and_all_providers_listed(monkeypatch):
    engine, _factory, client, headers = make_client(monkeypatch)
    monkeypatch.setattr(
        "app.ai.providers.ollama_provider.ollama_snapshot",
        lambda: {"status": "unavailable", "installed": {}, "running": None, "version": None, "error": "URLError"},
    )
    assert client.get("/api/v1/ai/providers").status_code == 401
    resp = client.get("/api/v1/ai/providers", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["active_provider"] == "demo"
    ids = {p["provider_id"] for p in body["providers"]}
    assert ids == {"groq", "ollama", "demo"}
    active = client.get("/api/v1/ai/providers/active", headers=headers)
    assert active.status_code == 200
    assert active.json()["provider_id"] == "demo"
    engine.dispose()


def test_groq_config_masks_secret_and_handles_connectivity_errors(monkeypatch):
    engine, factory, client, headers = make_client(monkeypatch)

    saved = client.put(
        "/api/v1/ai/providers/groq/config",
        headers=headers,
        json={"api_key": "gsk_live_supersecret_9876", "selected_model": "llama-3.3-70b-versatile"},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["api_key_configured"] is True
    assert saved.json()["api_key_masked"] == "gsk_••••9876"
    assert "gsk_live_supersecret_9876" not in json.dumps(saved.json())

    with factory() as session:
        row = session.scalar(select(AIProviderConfig).where(AIProviderConfig.provider_id == "groq"))
        assert row is not None
        assert row.encrypted_api_key != "gsk_live_supersecret_9876"
        assert decrypt_secret(row.encrypted_api_key) == "gsk_live_supersecret_9876"

    # Invalid API key (401)
    def bad_key_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Invalid API Key"}})

    monkeypatch.setattr(
        groq_provider,
        "_client",
        httpx.Client(transport=httpx.MockTransport(bad_key_handler)),
    )
    bad_test = client.post("/api/v1/ai/providers/groq/test", headers=headers, json={})
    assert bad_test.status_code == 200
    assert bad_test.json()["connected"] is False
    assert bad_test.json()["error_code"] == "GROQ_INVALID_API_KEY"

    # Rate limit (429) on inference
    def rate_limit_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "llama-3.3-70b-versatile"}]})
        return httpx.Response(
            429,
            headers={"Retry-After": "12"},
            json={"error": {"message": "Rate limit reached"}},
        )

    monkeypatch.setattr(
        groq_provider,
        "_client",
        httpx.Client(transport=httpx.MockTransport(rate_limit_handler)),
    )
    ok_test = client.post("/api/v1/ai/providers/groq/test", headers=headers, json={})
    assert ok_test.json()["connected"] is True

    act = client.post(
        "/api/v1/ai/providers/active",
        headers=headers,
        json={"provider_id": "groq", "model_id": "llama-3.3-70b-versatile"},
    )
    assert act.status_code == 200
    assert act.json()["provider_id"] == "groq"

    rate_limited = client.post(
        "/api/v1/ai/inference/generate",
        headers=headers,
        json={"prompt": "Summarize Python requirements."},
    )
    assert rate_limited.status_code == 429
    assert rate_limited.json()["detail"]["code"] == "GROQ_RATE_LIMITED"

    removed = client.delete("/api/v1/ai/providers/groq/config", headers=headers)
    assert removed.status_code == 200
    assert removed.json()["active_provider"] == "demo"
    engine.dispose()


def test_provider_switching_never_silently_falls_back_from_local_to_cloud(monkeypatch):
    engine, _factory, client, headers = make_client(monkeypatch)
    # Save a valid Groq config, but explicitly activate local Ollama
    client.put(
        "/api/v1/ai/providers/groq/config",
        headers=headers,
        json={"api_key": "gsk_live_valid_9999", "selected_model": "llama-3.3-70b-versatile"},
    )
    monkeypatch.setattr(
        "app.ai.providers.ollama_provider.ollama_snapshot",
        lambda: {"status": "healthy", "installed": {"gemma3:1b": {"size": 806000000}}, "running": [], "version": "0.6.0", "error": None},
    )
    act = client.post(
        "/api/v1/ai/providers/active",
        headers=headers,
        json={"provider_id": "ollama", "model_id": "gemma3:1b"},
    )
    assert act.status_code == 200

    # Now simulate Ollama going offline -> must fail explicitly, NOT call Groq!
    monkeypatch.setattr(
        "app.ai.providers.ollama_provider.ollama_snapshot",
        lambda: {"status": "unavailable", "installed": {}, "running": None, "version": None, "error": "URLError"},
    )
    monkeypatch.setattr(
        groq_provider,
        "_client",
        httpx.Client(
            transport=httpx.MockTransport(
                lambda _req: (_ for _ in ()).throw(AssertionError("Must not fall back to Groq"))
            )
        ),
    )
    resp = client.post(
        "/api/v1/ai/inference/generate",
        headers=headers,
        json={"prompt": "Hello"},
    )
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] in {"OLLAMA_NOT_RUNNING", "OLLAMA_NOT_INSTALLED"}
    engine.dispose()


def test_cloud_deployment_ollama_status_requires_companion_and_does_not_probe_localhost(monkeypatch):
    engine, _factory, client, headers = make_client(monkeypatch)
    monkeypatch.setattr(settings, "deployment_mode", "cloud")
    monkeypatch.setattr(
        "app.ai.providers.ollama_provider.ollama_snapshot",
        lambda: (_ for _ in ()).throw(AssertionError("Cloud backend must not probe 127.0.0.1")),
    )
    resp = client.get("/api/v1/ai/providers/ollama/status", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "companion_required"
    assert resp.json()["error_code"] == "LOCAL_COMPANION_REQUIRED"
    engine.dispose()


def test_unified_catalog_filters_and_model_details(monkeypatch):
    engine, _factory, client, headers = make_client(monkeypatch)
    monkeypatch.setattr(
        "app.services.model_management.ollama_snapshot",
        lambda: {"status": "unavailable", "installed": {}, "running": None, "running_status": "unavailable", "version": None, "error": "URLError"},
    )
    cat = client.get("/api/v1/ai/models/catalog?q=gemma", headers=headers)
    assert cat.status_code == 200
    ids = {item["model_id"] for item in cat.json()["items"]}
    assert "gemma3:1b" in ids
    assert "groq:gemma2-9b-it" in ids

    detail = client.get("/api/v1/ai/models/gemma3:1b", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["family"] == "Gemma 3"
    engine.dispose()


def test_recruiter_chat_uses_active_groq_demo_and_local_companion(monkeypatch):
    engine, _factory, client, headers = make_client(monkeypatch)
    chat = client.post("/api/v1/recruiter-chat/sessions", headers=headers).json()

    # 1. Demo mode deterministic response
    demo_msg = client.post(
        f"/api/v1/recruiter-chat/sessions/{chat['id']}/messages",
        headers=headers,
        json={"content": "What can you help me with?"},
    )
    assert demo_msg.status_code == 200
    last = demo_msg.json()["messages"][-1]
    assert last["metadata"]["provider"] == "demo"
    assert "Demo Mode is active" in last["content"]

    # 2. Groq Cloud response + streaming check
    def groq_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "llama-3.3-70b-versatile"}]})
        return httpx.Response(
            200,
            json={
                "model": "llama-3.3-70b-versatile",
                "choices": [{"message": {"content": "Groq recruiter answer."}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 4},
            },
        )

    monkeypatch.setattr(
        groq_provider,
        "_client",
        httpx.Client(transport=httpx.MockTransport(groq_handler)),
    )
    client.put(
        "/api/v1/ai/providers/groq/config",
        headers=headers,
        json={"api_key": "gsk_live_test_1111", "selected_model": "llama-3.3-70b-versatile"},
    )
    client.post(
        "/api/v1/ai/providers/active",
        headers=headers,
        json={"provider_id": "groq", "model_id": "llama-3.3-70b-versatile"},
    )
    groq_msg = client.post(
        f"/api/v1/recruiter-chat/sessions/{chat['id']}/messages",
        headers=headers,
        json={"content": "Explain how TF-IDF matching works."},
    )
    assert groq_msg.status_code == 200
    last_groq = groq_msg.json()["messages"][-1]
    assert last_groq["metadata"]["provider"] == "groq"
    assert last_groq["content"] == "Groq recruiter answer."

    # 3. Local Companion mediated response when active provider is ollama in cloud mode
    monkeypatch.setattr(settings, "deployment_mode", "cloud")
    client.post(
        "/api/v1/ai/providers/active",
        headers=headers,
        json={"provider_id": "ollama", "model_id": "gemma3:1b", "companion_verified": True},
    )
    comp_msg = client.post(
        f"/api/v1/recruiter-chat/sessions/{chat['id']}/messages",
        headers=headers,
        json={
            "content": "Summarize matching transparency.",
            "client_inference": {
                "provider_id": "ollama",
                "model_id": "gemma3:1b",
                "content": "Local Gemma companion answer.",
            },
        },
    )
    assert comp_msg.status_code == 200
    last_comp = comp_msg.json()["messages"][-1]
    assert last_comp["metadata"]["provider"] == "ollama"
    assert last_comp["metadata"]["execution_target"] == "local_companion"
    assert last_comp["content"] == "Local Gemma companion answer."
    engine.dispose()


def test_multiuser_auth_isolation_rbac_and_revocation(monkeypatch):
    engine, _factory, client, _shared_headers = make_client(monkeypatch)
    monkeypatch.setattr(settings, "ai_credentials_secret", "multiuser-audit-secret-32-chars-ok")
    monkeypatch.setattr(settings, "auth_signing_secret", "multiuser-signing-secret-32-chars")
    monkeypatch.setattr(settings, "model_admin_api_token", "model-admin-secret")

    # Hardware endpoint must require authentication
    assert client.get("/api/v1/ai/models/hardware").status_code == 401

    reg_a = client.post(
        "/api/v1/auth/register",
        json={"email": "alice@example.com", "password": "StrongPassword123!", "display_name": "Alice"},
    )
    assert reg_a.status_code == 201, reg_a.text
    assert reg_a.json()["user"]["role"] == "recruiter"
    token_a = reg_a.json()["access_token"]
    headers_a = {"Authorization": f"Bearer {token_a}"}

    reg_b = client.post(
        "/api/v1/auth/register",
        json={"email": "bob@example.com", "password": "AnotherPassword456!", "display_name": "Bob"},
    )
    assert reg_b.status_code == 201, reg_b.text
    token_b = reg_b.json()["access_token"]
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # Alice saves Groq credentials; Bob must NOT see or delete Alice's config
    put_a = client.put(
        "/api/v1/ai/providers/groq/config",
        headers=headers_a,
        json={"api_key": "gsk_alice_secret_key_1234", "selected_model": "llama-3.3-70b-versatile"},
    )
    assert put_a.status_code == 200
    assert put_a.json()["api_key_masked"] == "gsk_••••1234"

    prov_b = client.get("/api/v1/ai/providers", headers=headers_b)
    assert prov_b.status_code == 200
    groq_b = next(p for p in prov_b.json()["providers"] if p["provider_id"] == "groq")
    assert groq_b["api_key_configured"] is False
    assert groq_b["api_key_masked"] is None

    # Bob deleting Groq config does not remove Alice's config
    client.delete("/api/v1/ai/providers/groq/config", headers=headers_b)
    prov_a = client.get("/api/v1/ai/providers", headers=headers_a)
    groq_a = next(p for p in prov_a.json()["providers"] if p["provider_id"] == "groq")
    assert groq_a["api_key_configured"] is True
    assert groq_a["api_key_masked"] == "gsk_••••1234"

    # Ordinary recruiter cannot call model-admin routes even with X-Model-Admin-Token header
    admin_attempt = client.post(
        "/api/v1/models/install",
        headers={**headers_a, "X-Model-Admin-Token": "model-admin-secret"},
        json={"model_id": "gemma3:1b"},
    )
    assert admin_attempt.status_code == 403
    assert admin_attempt.json()["detail"]["code"] == "ADMIN_ROLE_REQUIRED"

    # In multi_user mode, shared ingestion token is rejected
    monkeypatch.setattr(settings, "auth_mode", "multi_user")
    assert client.get("/api/v1/ai/providers", headers=_shared_headers).status_code == 401

    # Logout revokes session token immediately
    assert client.get("/api/v1/auth/me", headers=headers_a).status_code == 200
    assert client.post("/api/v1/auth/logout", headers=headers_a).status_code == 200
    assert client.get("/api/v1/auth/me", headers=headers_a).status_code == 401

    # Re-login works and logout-all invalidates all tokens
    login_b = client.post(
        "/api/v1/auth/login",
        json={"email": "bob@example.com", "password": "AnotherPassword456!"},
    )
    assert login_b.status_code == 200
    token_b2 = login_b.json()["access_token"]
    assert client.post("/api/v1/auth/logout-all", headers={"Authorization": f"Bearer {token_b2}"}).status_code == 200
    assert client.get("/api/v1/auth/me", headers=headers_b).status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token_b2}"}).status_code == 401
    engine.dispose()


def test_public_demo_safeguards_labels_document_auth_and_owner_delete(tmp_path, monkeypatch):
    from app.models.entities import Application, Candidate, Resume
    from uuid import UUID

    engine, factory, client, _shared_headers = make_client(monkeypatch)
    monkeypatch.setattr(settings, "auth_signing_secret", "demo-safeguard-signing-secret-32")
    monkeypatch.setattr(settings, "resume_storage_dir", str(tmp_path / "resumes"))
    monkeypatch.setattr(settings, "storage_provider", "local")
    monkeypatch.setattr(
        "app.ai.providers.ollama_provider.ollama_snapshot",
        lambda: {"status": "healthy", "installed": {"gemma3:1b": {"size": 806000000}}, "running": [], "version": "0.40.24", "error": None},
    )

    alice_token = client.post(
        "/api/v1/auth/register",
        json={"email": "demo-alice@example.com", "password": "StrongPassword123!", "display_name": "Alice"},
    ).json()["access_token"]
    bob_token = client.post(
        "/api/v1/auth/register",
        json={"email": "demo-bob@example.com", "password": "StrongPassword456!", "display_name": "Bob"},
    ).json()["access_token"]
    alice_headers = {"Authorization": f"Bearer {alice_token}"}
    bob_headers = {"Authorization": f"Bearer {bob_token}"}

    # Provider labels: Demo Mode and Local Ollama
    assert client.get("/api/v1/ai/providers/active", headers=alice_headers).json()["provider_label"] == "Demo Mode"
    act = client.post(
        "/api/v1/ai/providers/active",
        headers=alice_headers,
        json={"provider_id": "ollama", "model_id": "gemma3:1b"},
    )
    assert act.status_code == 200
    assert act.json()["provider_label"] == "Local Ollama"

    # Private resume owned by Alice cannot be downloaded or deleted unauthenticated or by Bob
    job = client.post(
        "/api/v1/jobs",
        headers=alice_headers,
        json={"title": "Synthetic Role", "description": "Python SQL", "requirements": []},
    ).json()
    from app.ingestion.storage import new_storage_key, put_file

    src = tmp_path / "demo.pdf"
    src.write_bytes(b"%PDF-1.4\n%synthetic\n")
    key = new_storage_key(".pdf")
    put_file(src, key)
    cand_id, res_id = uuid4(), uuid4()
    with factory.begin() as session:
        session.add(Candidate(id=cand_id, display_name="Synthetic Demo"))
        session.add(
            Resume(
                id=res_id,
                candidate_id=cand_id,
                storage_key=key,
                content_sha256="e" * 64,
                media_type="application/pdf",
                original_filename="synthetic.pdf",
                processing_status="completed",
            )
        )
        session.add(Application(job_id=UUID(job["id"]), candidate_id=cand_id))

    assert client.get(f"/api/v1/resumes/{res_id}/download").status_code == 401
    assert client.get(f"/api/v1/resumes/{res_id}/download", headers=bob_headers).status_code == 404
    assert client.delete(f"/api/v1/resumes/{res_id}", headers=bob_headers).status_code == 404
    assert client.get(f"/api/v1/resumes/{res_id}/download", headers=alice_headers).status_code == 200
    assert client.delete(f"/api/v1/resumes/{res_id}", headers=alice_headers).status_code == 204
    assert client.get(f"/api/v1/resumes/{res_id}/download", headers=alice_headers).status_code == 404
    engine.dispose()

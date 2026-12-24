from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

COMPANION_ROOT = Path(__file__).resolve().parents[1]
if str(COMPANION_ROOT) not in sys.path:
    sys.path.insert(0, str(COMPANION_ROOT))

from app import main as companion_main  # noqa: E402
from app.downloads import DownloadManager  # noqa: E402
from app.security import PairingStore  # noqa: E402


def make_test_client(tmp_path: Path, monkeypatch):
    store = PairingStore(state_dir=tmp_path / "companion")
    monkeypatch.setattr(companion_main, "pairing_store", store)
    client = TestClient(companion_main.app, base_url="http://127.0.0.1:43110")
    return client, store


def test_companion_rejects_dns_rebinding_host_and_unauthorized_origin(tmp_path, monkeypatch):
    client, _store = make_test_client(tmp_path, monkeypatch)

    bad_host = client.get("/api/v1/local/status", headers={"Host": "evil.attacker.com:43110"})
    assert bad_host.status_code == 403
    assert bad_host.json()["detail"]["code"] == "INVALID_HOST_HEADER"

    bad_origin = client.get(
        "/api/v1/local/status",
        headers={"Host": "127.0.0.1:43110", "Origin": "https://evil.example"},
    )
    assert bad_origin.status_code == 403
    assert bad_origin.json()["detail"]["code"] == "INVALID_ORIGIN"

    preflight = client.options(
        "/api/v1/local/status",
        headers={
            "Host": "127.0.0.1:43110",
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Private-Network": "true",
        },
    )
    assert preflight.status_code == 204
    assert preflight.headers.get("access-control-allow-private-network") == "true"


def test_companion_pairing_and_authentication_required(tmp_path, monkeypatch):
    client, store = make_test_client(tmp_path, monkeypatch)

    unauth = client.get("/api/v1/local/models", headers={"Host": "127.0.0.1:43110"})
    assert unauth.status_code == 401
    assert unauth.json()["detail"]["code"] == "COMPANION_UNAUTHORIZED"

    bad_pair = client.post(
        "/api/v1/local/pair",
        headers={"Host": "127.0.0.1:43110"},
        json={"pairing_code": "000000"},
    )
    assert bad_pair.status_code == 401

    good_pair = client.post(
        "/api/v1/local/pair",
        headers={"Host": "127.0.0.1:43110"},
        json={"pairing_code": store.pairing_code},
    )
    assert good_pair.status_code == 200
    token = good_pair.json()["token"]
    assert token

    # Pairing tokens are stored hashed in pairing.json, never raw
    raw_file = (tmp_path / "companion" / "pairing.json").read_text(encoding="utf-8")
    assert token not in raw_file

    # Pairing code rotated immediately after use
    old_code_retry = client.post(
        "/api/v1/local/pair",
        headers={"Host": "127.0.0.1:43110"},
        json={"pairing_code": "000000"},
    )
    assert old_code_retry.status_code == 401

    monkeypatch.setattr(
        companion_main,
        "ollama_snapshot",
        lambda: {
            "ollama_installed": True,
            "status": "healthy",
            "version": "0.6.0",
            "installed": {"gemma3:1b": {"size": 806000000, "details": {"family": "gemma3"}}},
            "models": [],
            "running": [],
            "error": None,
        },
    )
    # Query-string token fallback is rejected
    qs_rejected = client.get(
        f"/api/v1/local/models?token={token}",
        headers={"Host": "127.0.0.1:43110"},
    )
    assert qs_rejected.status_code == 401

    authed = client.get(
        "/api/v1/local/models",
        headers={"Host": "127.0.0.1:43110", "Authorization": f"Bearer {token}"},
    )
    assert authed.status_code == 200
    assert authed.json()["count"] == 1
    assert authed.json()["items"][0]["model_id"] == "gemma3:1b"

    # Token revocation immediately invalidates bearer token
    revoked = client.post(
        "/api/v1/local/tokens/revoke",
        headers={"Host": "127.0.0.1:43110", "Authorization": f"Bearer {token}"},
    )
    assert revoked.status_code == 200
    after_revoke = client.get(
        "/api/v1/local/models",
        headers={"Host": "127.0.0.1:43110", "Authorization": f"Bearer {token}"},
    )
    assert after_revoke.status_code == 401


def test_companion_pairing_expiration_and_rate_limiting(tmp_path, monkeypatch):
    client, store = make_test_client(tmp_path, monkeypatch)

    # Expired pairing code is rejected and rotated
    store._state["pairing_code_expires_at"] = "2020-01-01T00:00:00+00:00"
    expired = client.post(
        "/api/v1/local/pair",
        headers={"Host": "127.0.0.1:43110"},
        json={"pairing_code": store._state["pairing_code"]},
    )
    assert expired.status_code == 401
    assert expired.json()["detail"]["code"] == "PAIRING_CODE_EXPIRED"

    # 5 failed pairing attempts trigger 429 rate limit
    for _ in range(5):
        r = client.post(
            "/api/v1/local/pair",
            headers={"Host": "127.0.0.1:43110"},
            json={"pairing_code": "000000"},
        )
        assert r.status_code == 401
    blocked = client.post(
        "/api/v1/local/pair",
        headers={"Host": "127.0.0.1:43110"},
        json={"pairing_code": store.pairing_code},
    )
    assert blocked.status_code == 429
    assert blocked.json()["detail"]["code"] == "PAIRING_RATE_LIMITED"


def test_companion_pull_rejects_unapproved_model_and_streams_real_progress_and_cancel(tmp_path, monkeypatch):
    client, store = make_test_client(tmp_path, monkeypatch)
    token = client.post(
        "/api/v1/local/pair",
        headers={"Host": "127.0.0.1:43110"},
        json={"pairing_code": store.pairing_code},
    ).json()["token"]
    headers = {"Host": "127.0.0.1:43110", "Authorization": f"Bearer {token}"}

    monkeypatch.setattr(
        companion_main,
        "ollama_snapshot",
        lambda: {
            "ollama_installed": True,
            "status": "healthy",
            "version": "0.6.0",
            "installed": {},
            "models": [],
            "running": [],
            "error": None,
        },
    )
    monkeypatch.setattr(
        companion_main,
        "detect_hardware",
        lambda *_args, **_kwargs: {
            "os_name": "Windows",
            "ram_total_bytes": 16_000_000_000,
            "ram_available_bytes": 12_000_000_000,
            "disk_available_bytes": 50_000_000_000,
            "ollama_status": "healthy",
        },
    )

    no_consent = client.post(
        "/api/v1/local/models/pull",
        headers=headers,
        json={"model_id": "gemma3:1b", "confirmed": False},
    )
    assert no_consent.status_code == 400

    injection = client.post(
        "/api/v1/local/models/pull",
        headers=headers,
        json={"model_id": "../etc/passwd", "confirmed": True},
    )
    assert injection.status_code == 422

    unapproved = client.post(
        "/api/v1/local/models/pull",
        headers=headers,
        json={"model_id": "arbitrary-unapproved:latest", "confirmed": True},
    )
    assert unapproved.status_code == 422

    # Real streaming progress -> Installed
    installed_state = {"done": False}

    def snap_fn():
        return {
            "ollama_installed": True,
            "status": "healthy",
            "version": "0.6.0",
            "installed": {"gemma3:1b": {"size": 806000000}} if installed_state["done"] else {},
            "running": [],
        }

    def fake_pull(_tag: str, _cancel: threading.Event):
        yield {"status": "pulling manifest"}
        yield {"status": "downloading", "digest": "sha256:aaa", "completed": 50, "total": 100}
        yield {"status": "verifying sha256 digest"}
        installed_state["done"] = True
        yield {"status": "success"}

    dm = DownloadManager(snapshot_fn=snap_fn, stream_pull_fn=fake_pull)
    monkeypatch.setattr(companion_main, "download_manager", dm)

    started = client.post(
        "/api/v1/local/models/pull",
        headers=headers,
        json={"model_id": "gemma3:1b", "confirmed": True},
    )
    assert started.status_code == 202
    download_id = started.json()["download_id"]

    with client.stream(
        "GET", f"/api/v1/local/downloads/{download_id}/events", headers=headers
    ) as stream_resp:
        assert stream_resp.status_code == 200
        events = [
            json.loads(line[6:])
            for line in stream_resp.iter_lines()
            if line.startswith("data: ")
        ]
    assert any(evt.get("download", {}).get("status") == "Installed" for evt in events)
    assert events[-1]["type"] == "done"

    # Cancellation
    pause_gate = threading.Event()

    def slow_pull(_tag: str, cancel_event: threading.Event):
        yield {"status": "downloading", "digest": "sha256:bbb", "completed": 10, "total": 100}
        pause_gate.wait(timeout=2.0)
        if cancel_event.is_set():
            return
        yield {"status": "success"}

    dm2 = DownloadManager(snapshot_fn=snap_fn, stream_pull_fn=slow_pull)
    monkeypatch.setattr(companion_main, "download_manager", dm2)
    started2 = client.post(
        "/api/v1/local/models/pull",
        headers=headers,
        json={"model_id": "gemma3:4b", "confirmed": True},
    )
    dl2 = started2.json()["download_id"]
    time.sleep(0.05)
    cancelled = client.post(f"/api/v1/local/downloads/{dl2}/cancel", headers=headers)
    pause_gate.set()
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "Cancelled"


def test_companion_activate_delete_and_inference(tmp_path, monkeypatch):
    client, store = make_test_client(tmp_path, monkeypatch)
    token = client.post(
        "/api/v1/local/pair",
        headers={"Host": "127.0.0.1:43110"},
        json={"pairing_code": store.pairing_code},
    ).json()["token"]
    headers = {"Host": "127.0.0.1:43110", "Authorization": f"Bearer {token}"}

    installed = {"gemma3:1b": {"size": 806000000}}
    monkeypatch.setattr(
        companion_main,
        "ollama_snapshot",
        lambda: {
            "ollama_installed": True,
            "status": "healthy",
            "version": "0.6.0",
            "installed": dict(installed),
            "models": [],
            "running": [],
            "error": None,
        },
    )
    act = client.post("/api/v1/local/models/gemma3:1b/activate", headers=headers)
    assert act.status_code == 200
    assert act.json()["active_model"] == "gemma3:1b"

    monkeypatch.setattr(
        companion_main,
        "chat_generate",
        lambda model, messages, **_kwargs: {
            "model_id": model,
            "content": "Local companion test OK",
            "duration_ms": 12,
            "prompt_tokens": 5,
            "generated_tokens": 4,
            "done_reason": "stop",
        },
    )
    inf = client.post(
        "/api/v1/local/inference/test",
        headers=headers,
        json={"model_id": "gemma3:1b", "prompt": "Say OK"},
    )
    assert inf.status_code == 200
    assert inf.json()["content"] == "Local companion test OK"

    deleted_calls = []
    monkeypatch.setattr(
        companion_main,
        "delete_model",
        lambda tag: (deleted_calls.append(tag), installed.pop(tag, None)),
    )
    rem = client.delete("/api/v1/local/models/gemma3:1b", headers=headers)
    assert rem.status_code == 200
    assert rem.json()["deleted"] is True
    assert deleted_calls == ["gemma3:1b"]
    assert store.active_model is None

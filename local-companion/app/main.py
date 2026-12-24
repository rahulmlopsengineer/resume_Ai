"""ResumeAI Windows Local Companion FastAPI application."""

from __future__ import annotations

import html
import json
from typing import Any

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.catalog import APPROVED_LOCAL_CATALOG
from app.config import config
from app.downloads import DownloadManager
from app.hardware import detect_hardware, evaluate_model_compatibility
from app.ollama_client import chat_generate, delete_model, ollama_snapshot, show_model
from app.security import (
    PairingStore,
    extract_bearer_or_companion_token,
    is_valid_local_host_header,
    validate_safe_model_identifier,
)

pairing_store = PairingStore()
download_manager = DownloadManager(snapshot_fn=ollama_snapshot)

app = FastAPI(title="ResumeAI Local Companion", version="0.1.0")


class PairRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pairing_code: str = Field(min_length=4, max_length=32)


class PullRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_id: str = Field(min_length=1, max_length=120)
    confirmed: bool = False


class InferenceTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_id: str | None = Field(default=None, max_length=120)
    prompt: str = Field(
        default="Reply with a short confirmation that local Ollama inference is working.",
        min_length=1,
        max_length=4000,
    )
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    context_length: int = Field(default=2048, ge=512, le=32768)
    timeout_seconds: int = Field(default=180, ge=1, le=600)
    messages: list[dict[str, str]] | None = None


def _apply_cors_headers(response, origin: str | None, request: Request) -> None:
    if origin and pairing_store.is_origin_allowed(origin):
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = (
            "Authorization, Content-Type, X-Companion-Token"
        )
        if request.headers.get("access-control-request-private-network") == "true":
            response.headers["Access-Control-Allow-Private-Network"] = "true"


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    host = request.headers.get("host")
    if not is_valid_local_host_header(host, config.port):
        return JSONResponse(
            status_code=403,
            content={
                "detail": {
                    "code": "INVALID_HOST_HEADER",
                    "message": "Rejected non-local Host header (DNS rebinding protection).",
                }
            },
        )
    origin = request.headers.get("origin")
    if origin and not pairing_store.is_origin_allowed(origin):
        return JSONResponse(
            status_code=403,
            content={
                "detail": {
                    "code": "INVALID_ORIGIN",
                    "message": (
                        f"Origin '{origin}' is not paired with this Local Companion. "
                        "Approve this origin at http://127.0.0.1:43110/ or via COMPANION_ALLOWED_ORIGINS."
                    ),
                }
            },
        )
    if request.method == "OPTIONS":
        preflight = JSONResponse(status_code=204, content=None)
        _apply_cors_headers(preflight, origin, request)
        return preflight

    response = await call_next(request)
    _apply_cors_headers(response, origin, request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cache-Control"] = "no-store"
    return response


def require_companion_auth(
    token: str | None = Depends(extract_bearer_or_companion_token),
) -> None:
    if not pairing_store.verify_token(token):
        raise HTTPException(
            401,
            detail={
                "code": "COMPANION_UNAUTHORIZED",
                "message": "Local Companion pairing token is missing or invalid. Pair in Settings → AI Models.",
            },
        )


@app.get("/", response_class=HTMLResponse)
def companion_local_console() -> str:
    snap = ollama_snapshot()
    origins = sorted(pairing_store.allowed_origins())
    origin_items = "".join(f"<li><code>{html.escape(o)}</code></li>" for o in origins)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>ResumeAI Local Companion</title>
<style>body{{font-family:Inter,Arial,sans-serif;background:#f8fafc;color:#0f172a;margin:32px auto;max-width:680px;padding:0 16px}}
.card{{background:#fff;border:1px solid #e2e8f0;border-radius:12px;padding:24px;margin-bottom:16px}}
.code{{font-size:28px;font-weight:700;letter-spacing:4px;color:#2563eb}}input,button{{padding:10px 12px;border-radius:8px;border:1px solid #e2e8f0;font-size:14px}}
button{{background:#2563eb;color:#fff;border-color:#2563eb;cursor:pointer}}</style></head>
<body>
<div class="card"><h1>ResumeAI Local Companion</h1>
<p>Listening strictly on <code>http://127.0.0.1:{config.port}</code>.</p>
<p>Ollama status: <b>{html.escape(str(snap['status']))}</b>{(' · v' + html.escape(str(snap['version']))) if snap.get('version') else ''}</p>
<p>One-time browser pairing code:</p><div class="code">{html.escape(pairing_store.pairing_code)}</div></div>
<div class="card"><h2>Authorize Deployed Frontend Origin (e.g. Vercel)</h2>
<form method="post" action="/local-ui/allow-origin"><input type="hidden" name="csrf" value="{html.escape(pairing_store.ui_csrf)}">
<input name="origin" placeholder="https://your-app.vercel.app" style="width:72%" required>
<button type="submit">Allow origin</button></form>
<ul>{origin_items}</ul>
<form method="post" action="/local-ui/revoke-all" style="margin-top:12px"><input type="hidden" name="csrf" value="{html.escape(pairing_store.ui_csrf)}">
<button type="submit" style="background:#dc2626;border-color:#dc2626">Revoke all paired tokens</button></form></div></body></html>"""


@app.post("/local-ui/allow-origin", response_class=HTMLResponse)
def allow_origin_from_ui(origin: str = Form(...), csrf: str = Form(...)) -> str:
    if csrf != pairing_store.ui_csrf:
        raise HTTPException(403, detail="Invalid CSRF token.")
    try:
        added = pairing_store.add_allowed_origin(origin)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    return f"<html><body><p>Origin authorized: <code>{html.escape(added)}</code>. <a href='/'>Back</a></p></body></html>"


@app.post("/local-ui/revoke-all", response_class=HTMLResponse)
def revoke_all_from_ui(csrf: str = Form(...)) -> str:
    if csrf != pairing_store.ui_csrf:
        raise HTTPException(403, detail="Invalid CSRF token.")
    count = pairing_store.revoke_all_tokens()
    return f"<html><body><p>Revoked {count} companion session token(s). <a href='/'>Back</a></p></body></html>"


@app.post("/api/v1/local/pair")
def pair_companion(payload: PairRequest, request: Request) -> dict[str, Any]:
    origin = request.headers.get("origin")
    return pairing_store.issue_token_for_code(payload.pairing_code, origin=origin)


@app.post("/api/v1/local/tokens/revoke")
def revoke_current_token(
    token: str | None = Depends(extract_bearer_or_companion_token),
) -> dict[str, Any]:
    if not token or not pairing_store.revoke_token(token):
        raise HTTPException(
            401,
            detail={
                "code": "COMPANION_UNAUTHORIZED",
                "message": "Valid companion token is required to revoke.",
            },
        )
    return {"revoked": True}


@app.get("/api/v1/local/status")
def get_local_status() -> dict[str, Any]:
    snap = ollama_snapshot()
    return {
        "companion_status": "healthy",
        "companion_id": pairing_store.companion_id,
        "companion_version": "0.1.0",
        "bind_host": config.host,
        "port": config.port,
        "ollama_installed": snap["ollama_installed"],
        "ollama_status": snap["status"],
        "ollama_version": snap["version"],
        "installed_model_count": len(snap["installed"]),
        "active_model": pairing_store.active_model,
        "requires_pairing": True,
    }


@app.get("/api/v1/local/hardware", dependencies=[Depends(require_companion_auth)])
def get_local_hardware() -> dict[str, Any]:
    snap = ollama_snapshot()
    return detect_hardware(
        ollama_status=snap["status"],
        ollama_version=snap.get("version"),
    )


@app.get("/api/v1/local/catalog", dependencies=[Depends(require_companion_auth)])
def get_local_catalog() -> dict[str, Any]:
    snap = ollama_snapshot()
    hw = detect_hardware(snap["status"], snap.get("version"))
    installed = snap.get("installed", {})
    items = []
    for model_id, entry in APPROVED_LOCAL_CATALOG.items():
        compat, reason = evaluate_model_compatibility(entry, hw)
        info = installed.get(entry["ollama_tag"], {})
        items.append(
            {
                **entry,
                "installed": bool(info),
                "installed_size_bytes": info.get("size"),
                "compatibility_status": compat,
                "compatibility_reason": reason,
                "is_active": pairing_store.active_model in {model_id, entry["ollama_tag"]},
            }
        )
    return {"items": items, "count": len(items), "ollama_status": snap["status"]}


@app.get("/api/v1/local/models", dependencies=[Depends(require_companion_auth)])
def get_installed_local_models() -> dict[str, Any]:
    snap = ollama_snapshot()
    last_used = pairing_store.last_used_by_model
    running_names = {
        str(row.get("name")) for row in snap.get("running", []) if row.get("name")
    }
    items = []
    for name, raw in snap.get("installed", {}).items():
        catalog_entry = APPROVED_LOCAL_CATALOG.get(name, {})
        details = raw.get("details") if isinstance(raw.get("details"), dict) else {}
        items.append(
            {
                "model_id": name,
                "name": catalog_entry.get("name") or name,
                "size_bytes": raw.get("size"),
                "family": catalog_entry.get("family") or details.get("family"),
                "parameter_count": catalog_entry.get("parameter_count") or details.get("parameter_size"),
                "quantization": details.get("quantization_level") or catalog_entry.get("quantization"),
                "runtime": "Ollama",
                "status": "running" if name in running_names else "installed",
                "active": pairing_store.active_model == name,
                "last_used_at": last_used.get(name),
                "modified_at": raw.get("modified_at"),
                "digest": raw.get("digest"),
            }
        )
    return {
        "ollama_status": snap["status"],
        "ollama_version": snap.get("version"),
        "active_model": pairing_store.active_model,
        "items": items,
        "count": len(items),
    }


@app.post("/api/v1/local/models/pull", status_code=202, dependencies=[Depends(require_companion_auth)])
def pull_local_model(payload: PullRequest) -> dict[str, Any]:
    if not payload.confirmed:
        raise HTTPException(
            400,
            detail={
                "code": "CONFIRMATION_REQUIRED",
                "message": "Explicit user consent is required before downloading local model weights.",
            },
        )
    model_id = validate_safe_model_identifier(payload.model_id)
    entry = APPROVED_LOCAL_CATALOG.get(model_id)
    if entry is None:
        raise HTTPException(
            422,
            detail={
                "code": "INVALID_MODEL_ID",
                "message": "Model identifier is not in the approved local companion catalog.",
            },
        )
    snap = ollama_snapshot()
    if snap["status"] != "healthy":
        raise HTTPException(
            503,
            detail={
                "code": "OLLAMA_NOT_RUNNING" if snap["ollama_installed"] else "OLLAMA_NOT_INSTALLED",
                "message": (
                    "Ollama is installed but not running. Start Ollama and retry."
                    if snap["ollama_installed"]
                    else "Ollama is not installed on this machine."
                ),
            },
        )
    hw = detect_hardware(snap["status"], snap.get("version"))
    size = entry.get("size_bytes")
    free = hw.get("disk_available_bytes")
    if size and free is not None and free < int(size * 1.2):
        raise HTTPException(
            507,
            detail={
                "code": "INSUFFICIENT_DISK_SPACE",
                "message": "Not enough free disk space for this model plus 20% working headroom.",
            },
        )
    return download_manager.start_download(model_id, entry["ollama_tag"])


@app.get("/api/v1/local/downloads", dependencies=[Depends(require_companion_auth)])
def list_local_downloads() -> dict[str, Any]:
    return {"items": download_manager.list_downloads()}


@app.get("/api/v1/local/downloads/{download_id}", dependencies=[Depends(require_companion_auth)])
def get_local_download(download_id: str) -> dict[str, Any]:
    rec = download_manager.get_download(download_id)
    if rec is None:
        raise HTTPException(404, detail={"code": "DOWNLOAD_NOT_FOUND", "message": "Download not found."})
    return rec


@app.get("/api/v1/local/downloads/{download_id}/events", dependencies=[Depends(require_companion_auth)])
def stream_local_download_events(download_id: str):
    if download_manager.get_download(download_id) is None:
        raise HTTPException(404, detail={"code": "DOWNLOAD_NOT_FOUND", "message": "Download not found."})

    def events():
        for evt in download_manager.iter_events(download_id):
            yield f"data: {json.dumps(evt)}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/v1/local/downloads/{download_id}/cancel", dependencies=[Depends(require_companion_auth)])
def cancel_local_download(download_id: str) -> dict[str, Any]:
    rec = download_manager.cancel_download(download_id)
    if rec is None:
        raise HTTPException(404, detail={"code": "DOWNLOAD_NOT_FOUND", "message": "Download not found."})
    return rec


@app.post("/api/v1/local/models/{model_id:path}/activate", dependencies=[Depends(require_companion_auth)])
def activate_local_model(model_id: str) -> dict[str, Any]:
    safe_id = validate_safe_model_identifier(model_id)
    snap = ollama_snapshot()
    if snap["status"] != "healthy":
        raise HTTPException(
            503,
            detail={
                "code": "OLLAMA_NOT_RUNNING" if snap["ollama_installed"] else "OLLAMA_NOT_INSTALLED",
                "message": "Local Ollama is unavailable.",
            },
        )
    if safe_id not in snap["installed"]:
        raise HTTPException(
            409,
            detail={
                "code": "MODEL_NOT_INSTALLED",
                "message": f"Model '{safe_id}' is not installed in Ollama.",
            },
        )
    pairing_store.set_active_model(safe_id)
    return {"active_model": safe_id, "activated": True}


@app.delete("/api/v1/local/models/{model_id:path}", dependencies=[Depends(require_companion_auth)])
def delete_local_model(model_id: str) -> dict[str, Any]:
    safe_id = validate_safe_model_identifier(model_id)
    snap = ollama_snapshot()
    if snap["status"] != "healthy":
        raise HTTPException(
            503,
            detail={"code": "OLLAMA_NOT_RUNNING", "message": "Local Ollama is unavailable."},
        )
    if safe_id not in snap["installed"]:
        raise HTTPException(
            404,
            detail={"code": "MODEL_NOT_INSTALLED", "message": f"Model '{safe_id}' is not installed."},
        )
    if pairing_store.active_model == safe_id:
        pairing_store.set_active_model(None)
    delete_model(safe_id)
    return {"model_id": safe_id, "deleted": True}


@app.get("/api/v1/local/models/{model_id:path}/details", dependencies=[Depends(require_companion_auth)])
def get_local_model_metadata(model_id: str) -> dict[str, Any]:
    safe_id = validate_safe_model_identifier(model_id)
    if safe_id not in APPROVED_LOCAL_CATALOG:
        snap = ollama_snapshot()
        if safe_id not in snap.get("installed", {}):
            raise HTTPException(
                404,
                detail={"code": "INVALID_MODEL_ID", "message": f"Model '{safe_id}' is not in the approved catalog or installed locally."},
            )
    try:
        return show_model(safe_id)
    except Exception as exc:
        raise HTTPException(
            404,
            detail={"code": "MODEL_DETAILS_UNAVAILABLE", "message": f"Could not inspect '{safe_id}'."},
        ) from exc


@app.post("/api/v1/local/inference", dependencies=[Depends(require_companion_auth)])
@app.post("/api/v1/local/inference/test", dependencies=[Depends(require_companion_auth)])
def run_local_inference(payload: InferenceTestRequest) -> dict[str, Any]:
    model_id = validate_safe_model_identifier(payload.model_id or pairing_store.active_model or "")
    snap = ollama_snapshot()
    if snap["status"] != "healthy":
        raise HTTPException(
            503,
            detail={
                "code": "OLLAMA_NOT_RUNNING" if snap["ollama_installed"] else "OLLAMA_NOT_INSTALLED",
                "message": "Local Ollama service is not running.",
            },
        )
    if model_id not in snap["installed"]:
        raise HTTPException(
            409,
            detail={
                "code": "MODEL_NOT_INSTALLED",
                "message": f"Model '{model_id}' is not installed locally.",
            },
        )
    messages = payload.messages or [{"role": "user", "content": payload.prompt}]
    try:
        result = chat_generate(
            model_id,
            messages,
            temperature=payload.temperature,
            context_length=payload.context_length,
            timeout_seconds=payload.timeout_seconds,
        )
        pairing_store.record_model_used(model_id)
        return result
    except Exception as exc:
        raise HTTPException(
            502,
            detail={"code": "LOCAL_INFERENCE_FAILED", "message": f"Local Ollama inference failed: {exc}"},
        ) from exc

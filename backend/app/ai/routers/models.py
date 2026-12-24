"""Unified AI model catalog and cloud-safe inventory API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.ai.models.catalog import get_unified_model_detail, list_unified_catalog
from app.ai.models.hardware import get_cloud_safe_hardware_snapshot
from app.ai.services.provider_service import build_provider, resolve_active_provider_state
from app.api.routes import current_user, db_session
from app.core.config import settings
from app.models.entities import User

router = APIRouter(prefix="/models", tags=["ai models"])


@router.get("/catalog")
def get_ai_model_catalog(
    q: str | None = Query(default=None, max_length=100),
    provider: str | None = Query(default=None, max_length=40),
    family: str | None = Query(default=None, max_length=60),
    category: str | None = Query(default=None, max_length=60),
    compatibility: str | None = Query(default=None, max_length=60),
    user: User = Depends(current_user),
    session: Session = Depends(db_session),
) -> dict:
    active_pid, active_model = resolve_active_provider_state(session, user.id)
    _, groq_meta = build_provider(session, user.id, "groq")
    cloud_mode = settings.deployment_mode == "cloud"
    items = list_unified_catalog(
        session,
        q=q,
        provider=provider,
        family=family,
        category=category,
        compatibility=compatibility,
        cloud_deployment=cloud_mode,
        groq_configured=bool(groq_meta.get("api_key_configured")),
        groq_active_model=str(groq_meta.get("selected_model") or ""),
        active_provider_id=active_pid,
        active_model_id=active_model,
    )
    return {
        "items": items,
        "count": len(items),
        "deployment_mode": settings.deployment_mode,
    }


@router.get("/installed")
def get_ai_installed_models(
    user: User = Depends(current_user),
    session: Session = Depends(db_session),
) -> dict:
    active_pid, active_model = resolve_active_provider_state(session, user.id)
    _, groq_meta = build_provider(session, user.id, "groq")
    cloud_mode = settings.deployment_mode == "cloud"
    if cloud_mode:
        # In cloud deployments, local Ollama models are discovered directly by the Windows Local Companion.
        items = [
            item
            for item in list_unified_catalog(
                session,
                cloud_deployment=True,
                groq_configured=bool(groq_meta.get("api_key_configured")),
                groq_active_model=str(groq_meta.get("selected_model") or ""),
                active_provider_id=active_pid,
                active_model_id=active_model,
            )
            if item.get("installed") and item.get("provider_id") != "ollama"
        ]
        return {
            "items": items,
            "count": len(items),
            "local_source": "companion_required",
            "note": "Connect the Windows Local Companion in the browser to inspect locally installed Ollama models.",
        }
    items = [
        item
        for item in list_unified_catalog(
            session,
            cloud_deployment=False,
            groq_configured=bool(groq_meta.get("api_key_configured")),
            groq_active_model=str(groq_meta.get("selected_model") or ""),
            active_provider_id=active_pid,
            active_model_id=active_model,
        )
        if item.get("installed")
    ]
    return {"items": items, "count": len(items), "local_source": "local_backend"}


@router.get("/hardware")
def get_ai_hardware(_user: User = Depends(current_user)) -> dict:
    return get_cloud_safe_hardware_snapshot()


@router.get("/{model_id:path}")
def get_ai_model_details(
    model_id: str,
    user: User = Depends(current_user),
    session: Session = Depends(db_session),
) -> dict:
    active_pid, active_model = resolve_active_provider_state(session, user.id)
    _, groq_meta = build_provider(session, user.id, "groq")
    model = get_unified_model_detail(
        session,
        model_id,
        cloud_deployment=settings.deployment_mode == "cloud",
        groq_configured=bool(groq_meta.get("api_key_configured")),
        groq_active_model=str(groq_meta.get("selected_model") or ""),
        active_provider_id=active_pid,
        active_model_id=active_model,
    )
    if model is None:
        raise HTTPException(
            404,
            detail={
                "code": "MODEL_NOT_FOUND",
                "message": "Model is not present in the configured model catalog.",
            },
        )
    return model

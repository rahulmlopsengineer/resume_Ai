"""Unified AI provider management API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.ai.providers.base import AIProviderError
from app.ai.schemas.provider import (
    ActiveProviderRequest,
    GroqConfigUpdate,
    GroqTestRequest,
)
from app.ai.services.provider_service import (
    activate_provider,
    build_provider,
    delete_groq_config,
    get_active_provider_summary,
    list_providers_status,
    save_groq_config,
    test_groq_connection,
)
from app.api.routes import current_user, db_session
from app.models.entities import User

router = APIRouter(prefix="/providers", tags=["ai providers"])


@router.get("")
def get_providers(
    user: User = Depends(current_user),
    session: Session = Depends(db_session),
) -> dict:
    return list_providers_status(session, user.id)


@router.get("/active")
def get_active_provider(
    user: User = Depends(current_user),
    session: Session = Depends(db_session),
) -> dict:
    return get_active_provider_summary(session, user.id)


@router.post("/active")
def set_active_provider(
    payload: ActiveProviderRequest,
    user: User = Depends(current_user),
    session: Session = Depends(db_session),
) -> dict:
    try:
        return activate_provider(
            session,
            user.id,
            provider_id=payload.provider_id,
            model_id=payload.model_id,
            verify_availability=payload.verify_availability,
            companion_verified=payload.companion_verified,
        )
    except AIProviderError as exc:
        raise HTTPException(exc.status_code, detail=exc.to_detail()) from exc


@router.post("/groq/test")
def test_groq_provider(
    payload: GroqTestRequest | None = None,
    user: User = Depends(current_user),
    session: Session = Depends(db_session),
) -> dict:
    body = payload or GroqTestRequest()
    try:
        return test_groq_connection(
            session,
            user.id,
            api_key=body.api_key,
            selected_model=body.selected_model,
            base_url=body.base_url,
        )
    except AIProviderError as exc:
        raise HTTPException(exc.status_code, detail=exc.to_detail()) from exc


@router.put("/groq/config")
def update_groq_config(
    payload: GroqConfigUpdate,
    user: User = Depends(current_user),
    session: Session = Depends(db_session),
) -> dict:
    try:
        return save_groq_config(
            session,
            user.id,
            api_key=payload.api_key,
            selected_model=payload.selected_model,
            base_url=payload.base_url,
            timeout_seconds=payload.timeout_seconds,
        )
    except AIProviderError as exc:
        raise HTTPException(exc.status_code, detail=exc.to_detail()) from exc


@router.delete("/groq/config")
def remove_groq_config(
    user: User = Depends(current_user),
    session: Session = Depends(db_session),
) -> dict:
    return delete_groq_config(session, user.id)


@router.get("/ollama/status")
def get_ollama_provider_status(
    user: User = Depends(current_user),
    session: Session = Depends(db_session),
) -> dict:
    provider, meta = build_provider(session, user.id, "ollama")
    health = provider.health_check()
    return {
        "provider_id": health.provider_id,
        "display_name": health.display_name,
        "status": health.status,
        "configured": health.configured,
        "is_active": bool(meta.get("is_active")),
        "selected_model": meta.get("selected_model"),
        "available_models": health.available_models,
        "message": health.message,
        "error_code": health.error_code,
        "actionable_hint": health.actionable_hint,
        "extra": health.extra,
    }

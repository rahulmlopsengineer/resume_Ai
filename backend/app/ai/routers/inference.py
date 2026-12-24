"""Unified AI inference and streaming test endpoints."""

from __future__ import annotations

import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.ai.providers.base import AIProviderError
from app.ai.schemas.provider import AIInferenceRequest
from app.ai.services.inference_service import run_inference, stream_inference
from app.api.routes import current_user, db_session, owned_job
from app.cdm.service import job_cdm
from app.llm.service import SYSTEM_PROMPT
from app.models.entities import User

router = APIRouter(prefix="/inference", tags=["ai inference"])


def _build_messages(
    session: Session, user: User, payload: AIInferenceRequest
) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = [
        {"role": "system", "content": payload.system_prompt or SYSTEM_PROMPT}
    ]
    if payload.job_id:
        try:
            job = owned_job(session, UUID(payload.job_id), user)
        except ValueError as exc:
            raise HTTPException(
                422,
                detail={"code": "INVALID_JOB_ID", "message": "Invalid job UUID."},
            ) from exc
        context = job_cdm(session, job)
        sanitized_context = {
            key: context[key]
            for key in (
                "job_title",
                "required_skills",
                "preferred_skills",
                "experience_requirements",
                "education_requirements",
                "requirements",
            )
            if key in context
        }
        messages.append(
            {
                "role": "system",
                "content": "Approved job context (sanitized CDM): "
                + json.dumps(sanitized_context, ensure_ascii=False)[:6000],
            }
        )
    messages.append({"role": "user", "content": payload.prompt})
    return messages


@router.post("/generate")
def generate_ai_response(
    payload: AIInferenceRequest,
    user: User = Depends(current_user),
    session: Session = Depends(db_session),
) -> dict:
    messages = _build_messages(session, user, payload)
    try:
        result = run_inference(
            session,
            user.id,
            messages,
            provider_id=payload.provider_id,
            model_id=payload.model_id,
            temperature=payload.temperature,
            max_tokens=payload.max_tokens,
            context_length=payload.context_length,
            timeout_seconds=payload.timeout_seconds,
        )
    except AIProviderError as exc:
        raise HTTPException(exc.status_code, detail=exc.to_detail()) from exc
    return {
        "provider_id": result.provider_id,
        "provider_label": result.provider_label,
        "model_id": result.model_id,
        "content": result.content,
        "is_cloud": result.is_cloud,
        "duration_ms": result.duration_ms,
        "prompt_tokens": result.prompt_tokens,
        "generated_tokens": result.generated_tokens,
        "done_reason": result.done_reason,
    }


@router.post("/stream")
def stream_ai_response(
    payload: AIInferenceRequest,
    user: User = Depends(current_user),
    session: Session = Depends(db_session),
):
    messages = _build_messages(session, user, payload)
    try:
        provider_id, model_id, is_cloud, iterator = stream_inference(
            session,
            user.id,
            messages,
            provider_id=payload.provider_id,
            model_id=payload.model_id,
            temperature=payload.temperature,
            max_tokens=payload.max_tokens,
            context_length=payload.context_length,
            timeout_seconds=payload.timeout_seconds,
        )
    except AIProviderError as exc:
        raise HTTPException(exc.status_code, detail=exc.to_detail()) from exc

    def events():
        yield "data: " + json.dumps(
            {
                "type": "meta",
                "provider_id": provider_id,
                "model_id": model_id,
                "is_cloud": is_cloud,
            }
        ) + "\n\n"
        try:
            for chunk in iterator:
                yield "data: " + json.dumps(chunk) + "\n\n"
        except AIProviderError as exc:
            yield "data: " + json.dumps(
                {"type": "error", "code": exc.code, "message": exc.message}
            ) + "\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

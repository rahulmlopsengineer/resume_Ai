"""Unified AI router aggregation."""

from fastapi import APIRouter

from app.ai.routers.inference import router as inference_router
from app.ai.routers.models import router as models_router
from app.ai.routers.providers import router as providers_router

ai_router = APIRouter(prefix="/ai")
ai_router.include_router(providers_router)
ai_router.include_router(models_router)
ai_router.include_router(inference_router)

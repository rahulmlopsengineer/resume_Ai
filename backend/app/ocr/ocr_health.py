"""Readiness and resource snapshots for the local OCR subsystem."""

from datetime import datetime, timezone
import shutil

from app.core.config import settings
from app.ocr.ocr_manager import model_status, package_status
from app.services.model_management import hardware_snapshot


def health_snapshot(selected_provider: str | None = None) -> dict:
    model = model_status()
    # Avoid contacting Ollama from an OCR health check.
    hardware = hardware_snapshot(ollama={"status": "not_checked", "running": None})
    return {
        "status": "healthy" if model["installed"] else "degraded",
        "selected_provider": selected_provider or settings.resume_ocr_backend,
        "liteparse": package_status(),
        "model": model,
        "cpu_usage_percent": hardware.get("cpu_usage_percent"),
        "ram_total_bytes": hardware.get("ram_total_bytes"),
        "ram_available_bytes": hardware.get("ram_available_bytes"),
        "ocr_worker_limit": settings.ocr_max_concurrent_jobs,
        "ocr_queue_wait_timeout_seconds": settings.ocr_queue_wait_timeout_seconds,
        "ocr_processing_timeout_seconds": settings.ocr_processing_timeout_seconds,
        "ollama_endpoint": settings.ollama_base_url,
        "ollama_executable_detected": bool(shutil.which("ollama")),
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }

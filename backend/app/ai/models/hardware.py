"""Hardware snapshot delegation for local vs cloud deployments."""

from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.services.model_management import hardware_snapshot


def get_cloud_safe_hardware_snapshot() -> dict[str, Any]:
    """Return local host hardware in local mode, or explicit companion notice in cloud mode."""
    if settings.deployment_mode == "cloud":
        return {
            "source": "cloud_backend",
            "local_hardware_accessible": False,
            "note": "Hardware detection runs on your computer via the ResumeAI Local Companion, not on the cloud server.",
        }
    snap = hardware_snapshot()
    return {
        "source": "local_backend",
        "local_hardware_accessible": True,
        **snap,
    }

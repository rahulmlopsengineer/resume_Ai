"""LiteParse configuration and model directory setup."""

import os
from pathlib import Path

from app.core.config import settings

OCR_PROVIDER_ID = "liteparse:ocria-nano"


def model_directory() -> Path:
    return Path(settings.liteparse_model_dir).expanduser().resolve()


def configure_model_directory() -> Path:
    directory = model_directory()
    # The package reads this variable during its first import. This never creates
    # or downloads model files; installation is an explicit administrator action.
    os.environ["LITEPARSE_MODEL_DIR"] = str(directory)
    return directory


def selected_provider(session=None) -> str:
    """Use the persisted provider so API and separate worker processes agree."""
    if session is None:
        return settings.resume_ocr_backend
    from app.models.entities import ModelFeatureSetting

    record = session.get(ModelFeatureSetting, "resume_ocr")
    if record is None or not record.enabled:
        return settings.resume_ocr_backend
    return record.model_id if record.model_id in {"legacy", "ocria-nano"} else settings.resume_ocr_backend

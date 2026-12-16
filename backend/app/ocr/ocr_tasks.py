"""Persisted status updates for the existing model installation task table."""

import logging
from datetime import datetime, timezone
from uuid import UUID

from app.db.base import SessionLocal
from app.models.entities import ModelInstallTask
from app.ocr.ocr_manager import install_model, remove_model

logger = logging.getLogger("resumeai.ocr")


def run_model_install(task_id: UUID) -> None:
    try:
        with SessionLocal() as session:
            task = session.get(ModelInstallTask, task_id)
            if task is None or task.cancel_requested:
                return
            task.status = "downloading"
            task.message = "Downloading OCRia-nano through LiteParse; package verifies SHA-256"
            task.updated_at = datetime.now(timezone.utc)
            session.commit()
        status = install_model()
        with SessionLocal() as session:
            task = session.get(ModelInstallTask, task_id)
            if task:
                task.status = "completed"
                task.progress_percent = 100
                task.message = f"Installed and verified {status['model_version']}"
                task.completed_at = datetime.now(timezone.utc)
                task.updated_at = task.completed_at
                session.commit()
    except Exception as exc:
        logger.warning("ocr_model_install_failed task_id=%s error_category=%s", task_id, type(exc).__name__)
        with SessionLocal() as session:
            task = session.get(ModelInstallTask, task_id)
            if task:
                task.status = "failed"
                task.message = "OCRia-nano installation failed"
                task.error_message = "LiteParse could not install or verify the local OCRia-nano model. Check backend logs and local connectivity."
                task.completed_at = datetime.now(timezone.utc)
                task.updated_at = task.completed_at
                session.commit()


def run_model_removal(task_id: UUID) -> None:
    try:
        remove_model()
        with SessionLocal() as session:
            task = session.get(ModelInstallTask, task_id)
            if task:
                task.status = "completed"
                task.progress_percent = 100
                task.message = "OCRia-nano removed and verified"
                task.completed_at = datetime.now(timezone.utc)
                task.updated_at = task.completed_at
                session.commit()
    except Exception as exc:
        logger.warning("ocr_model_remove_failed task_id=%s error_category=%s", task_id, type(exc).__name__)
        with SessionLocal() as session:
            task = session.get(ModelInstallTask, task_id)
            if task:
                task.status = "failed"
                task.message = "OCRia-nano removal failed"
                task.error_message = "LiteParse could not remove the local OCRia-nano model."
                task.completed_at = datetime.now(timezone.utc)
                task.updated_at = task.completed_at
                session.commit()

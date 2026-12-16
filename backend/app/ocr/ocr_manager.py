"""Manage LiteParse package/model state and explicit model lifecycle actions."""

import importlib.util
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from app.ocr.ocr_config import OCR_PROVIDER_ID, configure_model_directory, model_directory


def _liteparse_module():
    configure_model_directory()
    from liteparse import models  # type: ignore[import-not-found]

    return models


def _model_entries() -> list[dict[str, Any]]:
    models = _liteparse_module()
    entries = models.list()
    if isinstance(entries, dict):
        raw_entries = entries.get("models", entries.get("items"))
        if raw_entries is None:
            raw_entries = [
                {"name": key, **(value if isinstance(value, dict) else {})}
                for key, value in entries.items()
            ]
        entries = raw_entries
    if not isinstance(entries, (list, tuple)):
        entries = [entries]
    normalized = []
    for item in entries:
        if isinstance(item, dict):
            normalized.append(item)
        else:
            normalized.append({"name": getattr(item, "name", str(item)), "version": getattr(item, "version", None)})
    return normalized


def package_status() -> dict[str, Any]:
    try:
        present = importlib.util.find_spec("liteparse") is not None
    except (ImportError, ValueError):
        present = False
    try:
        package_version = version("liteparse") if present else None
    except PackageNotFoundError:
        package_version = None
    return {"installed": present, "version": package_version}


def model_status() -> dict[str, Any]:
    package = package_status()
    directory = model_directory()
    state: dict[str, Any] = {
        "model_id": OCR_PROVIDER_ID,
        "model_name": "OCRia-nano",
        "model_version": None,
        "installed": False,
        "verified": False,
        "verification_method": "LiteParse native model registry; pull verifies SHA-256",
        "storage_path": str(directory),
        "package_installed": package["installed"],
        "liteparse_version": package["version"],
        "status": "package_missing" if not package["installed"] else "not_installed",
    }
    if not package["installed"]:
        return state
    try:
        entries = _model_entries()
    except Exception as exc:
        state.update({"status": "model_registry_unavailable", "registry_error": type(exc).__name__})
        return state
    found = next(
        (item for item in entries if "ocria-nano" in str(item.get("name", item.get("id", item.get("model", "")))).casefold()),
        None,
    )
    if found:
        model_version = str(found.get("version") or found.get("model_version") or "OCRia-nano-1.5")
        state.update({"installed": True, "verified": True, "model_version": model_version, "status": "ready"})
    return state


def install_model() -> dict[str, Any]:
    models = _liteparse_module()
    models.pull("ocria-nano")
    status = model_status()
    if not status["installed"] or not status["verified"]:
        raise RuntimeError("LiteParse pull finished but OCRia-nano was not listed as installed.")
    return status


def remove_model() -> dict[str, Any]:
    models = _liteparse_module()
    models.rm("ocria-nano")
    status = model_status()
    if status["installed"]:
        raise RuntimeError("LiteParse still reports OCRia-nano as installed after removal.")
    return status


def providers() -> list[dict[str, Any]]:
    status = model_status()
    return [
        {"provider_id": "pypdf", "name": "Embedded PDF text", "local": True, "available": True},
        {"provider_id": OCR_PROVIDER_ID, "name": "LiteParse + OCRia-nano", "local": True, "available": bool(status["installed"]), "model_status": status["status"]},
        {"provider_id": "tesseract", "name": "LiteParse + Tesseract", "local": True, "available": False, "note": "Legacy configuration only; OCRia-nano is the managed provider."},
    ]

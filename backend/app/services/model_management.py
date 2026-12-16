"""Local model inventory and Ollama operations with persisted task status."""

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import platform
import ctypes
import re
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.base import SessionLocal
from app.models.entities import ModelFeatureSetting, ModelInstallTask, ModelTestRun

GB = 1_000_000_000
CATALOG: dict[str, dict[str, Any]] = {
    "gemma3:1b": {
        "model_id": "gemma3:1b",
        "name": "Gemma 3 1B",
        "provider": "Google via Ollama",
        "category": "language_model",
        "version": "gemma3:1b",
        "size_bytes": 806_000_000,
        "size_source": "Ollama catalog",
        "purpose": "Local interpretation of recruiter requests into validated filter JSON.",
        "architecture": "Gemma 3, 1B parameters",
        "supported_tasks": ["text generation", "JSON filter interpretation"],
        "context_length": 32_000,
        "context_source": "Ollama catalog",
        "license": "Gemma Terms of Use",
        "license_url": "https://ai.google.dev/gemma/terms",
        "documentation_url": "https://ollama.com/library/gemma3:1b",
        "install_method": "ollama",
        "ollama_tag": "gemma3:1b",
        "features": ["recruiter_chat", "natural_language_filtering"],
        "minimum_ram_bytes": 4 * GB,
        "recommended_ram_bytes": 8 * GB,
        "minimum_vram_bytes": None,
        "requirements_confidence": "estimate",
    },
    "gemma3:4b": {
        "model_id": "gemma3:4b",
        "name": "Gemma 3 4B",
        "provider": "Google via Ollama",
        "category": "language_model",
        "version": "gemma3:4b",
        "size_bytes": 3_400_000_000,
        "size_source": "Ollama catalog",
        "purpose": "A larger local language model for recruiter request interpretation.",
        "architecture": "Gemma 3, 4B parameters",
        "supported_tasks": [
            "text generation",
            "JSON filter interpretation",
            "image input",
        ],
        "context_length": 128_000,
        "context_source": "Ollama catalog",
        "license": "Gemma Terms of Use",
        "license_url": "https://ai.google.dev/gemma/terms",
        "documentation_url": "https://ollama.com/library/gemma3:4b",
        "install_method": "ollama",
        "ollama_tag": "gemma3:4b",
        "features": ["recruiter_chat", "natural_language_filtering"],
        "minimum_ram_bytes": 8 * GB,
        "recommended_ram_bytes": 16 * GB,
        "minimum_vram_bytes": None,
        "requirements_confidence": "estimate",
    },
    "embeddinggemma": {
        "model_id": "embeddinggemma",
        "name": "EmbeddingGemma",
        "provider": "Google via Ollama",
        "category": "embedding_model",
        "version": "embeddinggemma",
        "size_bytes": None,
        "size_source": "Reported by local Ollama after installation",
        "purpose": "Optional local semantic similarity review candidates; never a qualification verdict.",
        "architecture": "Text embedding model",
        "supported_tasks": ["local text embeddings", "semantic review candidates"],
        "context_length": None,
        "context_source": "Model-dependent",
        "license": "See model terms in Ollama library",
        "license_url": None,
        "documentation_url": "https://ollama.com/library/embeddinggemma",
        "install_method": "ollama",
        "ollama_tag": "embeddinggemma",
        "features": ["semantic_matching"],
        "minimum_ram_bytes": None,
        "recommended_ram_bytes": None,
        "minimum_vram_bytes": None,
        "requirements_confidence": "unknown",
    },
    "resumeai:tfidf-baseline": {
        "model_id": "resumeai:tfidf-baseline",
        "name": "ResumeAI TF-IDF baseline",
        "provider": "scikit-learn",
        "category": "matching",
        "version": "tfidf-cosine-v2",
        "size_bytes": None,
        "size_source": "No separate model download",
        "purpose": "Existing lexical similarity and skill evidence matching.",
        "architecture": "TF-IDF vectorizer with cosine similarity and taxonomy skill coverage",
        "supported_tasks": ["resume matching", "skill evidence"],
        "context_length": None,
        "context_source": "Not applicable",
        "license": "Project dependencies",
        "license_url": None,
        "documentation_url": None,
        "install_method": "bundled",
        "ollama_tag": None,
        "features": ["resume_matching"],
        "minimum_ram_bytes": None,
        "recommended_ram_bytes": None,
        "minimum_vram_bytes": None,
        "requirements_confidence": "not_applicable",
    },
    "liteparse:ocria-nano": {
        "model_id": "liteparse:ocria-nano",
        "name": "OCRia Nano via LiteParse",
        "provider": "OCRia / LiteParse",
        "category": "ocr",
        "version": "ocria-nano",
        "size_bytes": None,
        "size_source": "Unavailable until the optional model package is provisioned",
        "purpose": "Local OCR and layout extraction for scanned PDF resumes when configured.",
        "architecture": "OCR model exposed through the LiteParse adapter",
        "supported_tasks": ["PDF OCR", "page text extraction"],
        "context_length": None,
        "context_source": "Not applicable",
        "license": "See upstream model and LiteParse terms",
        "license_url": "https://github.com/run-llama/liteparse",
        "documentation_url": "https://developers.llamaindex.ai/liteparse/",
        "install_method": "manual_optional_dependency",
        "ollama_tag": None,
        "features": ["resume_ocr"],
        "minimum_ram_bytes": None,
        "recommended_ram_bytes": None,
        "minimum_vram_bytes": None,
        "requirements_confidence": "unknown",
    },
}


def _json_get(url: str, timeout: float = 2.0) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        value = json.loads(response.read(2_000_000))
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def ollama_snapshot() -> dict[str, Any]:
    base = settings.ollama_base_url.rstrip("/")
    try:
        version = _json_get(f"{base}/api/version")
        tags = _json_get(f"{base}/api/tags")
        try:
            running = _json_get(f"{base}/api/ps")
            running_models = [
                row for row in running.get("models", []) if isinstance(row, dict)
            ]
            running_status = "available"
        except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError):
            running_models = None
            running_status = "unavailable"
        models = tags.get("models", [])
        return {
            "status": "healthy",
            "version": version.get("version"),
            "installed": {
                str(row.get("name", "")): row for row in models if isinstance(row, dict)
            },
            "running": running_models,
            "running_status": running_status,
            "error": None,
        }
    except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError) as exc:
        return {
            "status": "unavailable",
            "version": None,
            "installed": {},
            "running": None,
            "running_status": "unavailable",
            "error": type(exc).__name__,
        }


def _memory_snapshot() -> tuple[int | None, int | None]:
    if os.name == "nt":
        try:

            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            value = MemoryStatus()
            value.dwLength = ctypes.sizeof(value)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(value)):
                return int(value.ullTotalPhys), int(value.ullAvailPhys)
        except (AttributeError, OSError):
            return None, None
    if platform.system() == "Linux":
        try:
            values = {}
            with open("/proc/meminfo", encoding="ascii") as stream:
                for line in stream:
                    key, remainder = line.split(":", 1)
                    if key in {"MemTotal", "MemAvailable"}:
                        values[key] = int(remainder.strip().split()[0]) * 1024
            return values.get("MemTotal"), values.get("MemAvailable")
        except (OSError, ValueError, IndexError):
            return None, None
    try:
        import psutil  # type: ignore[import-not-found]

        memory = psutil.virtual_memory()
        return int(memory.total), int(memory.available)
    except (ImportError, OSError):
        return None, None


def model_store_disk_available() -> int | None:
    """Return free bytes at the configured/default Ollama model store, if measurable."""
    target = os.environ.get("OLLAMA_MODELS") or os.path.join(
        os.path.expanduser("~"), ".ollama", "models"
    )
    while target and not os.path.exists(target):
        parent = os.path.dirname(target)
        if parent == target:
            break
        target = parent
    try:
        return int(shutil.disk_usage(target or os.getcwd()).free)
    except OSError:
        return None


def _cpu_model_name() -> str | None:
    if os.name == "nt":
        try:
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            )
            with key:
                value, _ = winreg.QueryValueEx(key, "ProcessorNameString")
            if isinstance(value, str) and value.strip():
                return value.strip()
        except (ImportError, OSError):
            pass
    return os.environ.get("PROCESSOR_IDENTIFIER") or platform.processor() or None


def local_ocr_inventory() -> dict[str, Any]:
    """Report OCR tools and ResumeAI's LiteParse integration state."""
    import importlib.util

    tesseract = shutil.which("tesseract")
    tesseract_version = None
    tesseract_languages: list[str] | None = None
    if tesseract:
        try:
            result = subprocess.run(
                [tesseract, "--version"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if result.returncode == 0 and result.stdout.strip():
                tesseract_version = result.stdout.splitlines()[0][:120]
            language_result = subprocess.run(
                [tesseract, "--list-langs"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if language_result.returncode == 0:
                tesseract_languages = [
                    line.strip()
                    for line in language_result.stdout.splitlines()[1:]
                    if line.strip()
                ]
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        liteparse_available = importlib.util.find_spec("liteparse") is not None
    except (ImportError, ValueError):
        liteparse_available = False
    try:
        paddleocr_available = importlib.util.find_spec("paddleocr") is not None
    except (ImportError, ValueError):
        paddleocr_available = False
    try:
        from app.ocr.ocr_manager import model_status

        ocria = model_status()
    except Exception:
        ocria = {
            "installed": False,
            "verified": False,
            "status": "unavailable",
            "model_version": None,
            "storage_path": None,
            "liteparse_version": None,
        }
    return {
        "tesseract": {
            "detected": bool(tesseract),
            "executable_available": bool(tesseract),
            "version": tesseract_version,
            "languages": tesseract_languages,
            "integrated_with_resume_parser": False,
        },
        "paddleocr": {
            "detected": paddleocr_available,
            "integrated_with_resume_parser": False,
        },
        "liteparse": {
            "python_package_detected": liteparse_available,
            "configured": settings.resume_ocr_backend == "ocria-nano",
            "version": ocria.get("liteparse_version"),
            "ocria_installed": ocria.get("installed", False),
            "ocria_verified": ocria.get("verified", False),
            "ocria_model_version": ocria.get("model_version"),
            "model_directory": ocria.get("storage_path"),
            "integrated_with_resume_parser": True,
        },
        "note": "When OCRia-nano is selected, the existing worker uses pypdf for text-rich PDF pages and local LiteParse OCRia for scanned or low-text pages.",
    }


def hardware_snapshot(ollama: dict[str, Any] | None = None) -> dict[str, Any]:
    ram_total = ram_available = cpu_percent = None
    ram_total, ram_available = _memory_snapshot()
    try:
        import psutil  # type: ignore[import-not-found]

        cpu_percent = float(psutil.cpu_percent(interval=0.05))
    except (ImportError, OSError):
        pass

    disk_free = disk_total = None
    storage_path = settings.resume_storage_dir
    while storage_path and not os.path.exists(storage_path):
        parent = os.path.dirname(storage_path)
        if parent == storage_path:
            break
        storage_path = parent
    try:
        disk = shutil.disk_usage(storage_path or os.getcwd())
        disk_free, disk_total = int(disk.free), int(disk.total)
    except OSError:
        pass

    gpu_name = gpu_driver_version = cuda_version = vram_total = vram_used = (
        gpu_utilization
    ) = None
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            result = subprocess.run(
                [
                    nvidia_smi,
                    "--query-gpu=name,driver_version,memory.total,memory.used,utilization.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if result.returncode == 0 and result.stdout.strip():
                fields = [
                    part.strip() for part in result.stdout.splitlines()[0].split(",")
                ]
                gpu_name, gpu_driver_version = fields[0], fields[1]
                vram_total, vram_used = (int(fields[i]) * 1024 * 1024 for i in (2, 3))
                gpu_utilization = float(fields[4])
                header = subprocess.run(
                    [nvidia_smi], capture_output=True, text=True, timeout=2, check=False
                ).stdout
                cuda_match = re.search(r"CUDA (?:UMD )?Version:\s*([\d.]+)", header)
                cuda_version = cuda_match.group(1) if cuda_match else None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    storage = ollama or ollama_snapshot()
    return {
        "cpu_name": _cpu_model_name(),
        "python_version": platform.python_version(),
        "cpu_cores": os.cpu_count(),
        "cpu_usage_percent": cpu_percent,
        "ram_total_bytes": ram_total,
        "ram_available_bytes": ram_available,
        "gpu_name": gpu_name,
        "gpu_driver_version": gpu_driver_version,
        "cuda_version": cuda_version,
        "nvidia_smi_available": bool(nvidia_smi),
        "vram_total_bytes": vram_total,
        "vram_used_bytes": vram_used,
        "gpu_usage_percent": gpu_utilization,
        "vram_available_bytes": max(vram_total - vram_used, 0)
        if vram_total is not None and vram_used is not None
        else None,
        "cuda_runtime_status": "nvidia_driver_detected_runtime_not_tested"
        if cuda_version
        else "unavailable_or_not_reported",
        "disk_total_bytes": disk_total,
        "disk_available_bytes": disk_free,
        "ollama_model_store_available_bytes": model_store_disk_available(),
        "ollama_status": storage.get("status", "unknown"),
        "ollama_version": storage.get("version"),
        "metric_source": {
            "cpu_cores": "operating system",
            "disk": "operating system",
            "ram": "Windows GlobalMemoryStatusEx or /proc/meminfo; psutil fallback",
            "gpu": "nvidia-smi if available",
            "cuda_version": "nvidia-smi if available",
        },
    }


def get_model_catalog(session: Session) -> list[dict[str, Any]]:
    snapshot = ollama_snapshot()
    settings_rows = session.scalars(select(ModelFeatureSetting)).all()
    test_rows = session.scalars(
        select(ModelTestRun).order_by(ModelTestRun.tested_at.desc())
    ).all()
    active_by_feature = {
        row.feature: row.model_id for row in settings_rows if row.enabled
    }
    latest_test: dict[tuple[str, str], str] = {}
    for run in test_rows:
        latest_test.setdefault((run.model_id, run.feature), run.status)
    result = []
    for model_id, entry in CATALOG.items():
        model = dict(entry)
        installed_info = (
            snapshot["installed"].get(model.get("ollama_tag"), {})
            if model.get("ollama_tag")
            else {}
        )
        if model["install_method"] == "ollama":
            model["installed"] = bool(installed_info)
            model["installed_size_bytes"] = installed_info.get("size")
            model["ollama_service_status"] = snapshot["status"]
        elif model["install_method"] == "bundled":
            model["installed"] = True
            model["installed_size_bytes"] = None
            model["ollama_service_status"] = "not_required"
        else:
            try:
                from app.ocr.ocr_manager import model_status

                ocr_state = model_status()
            except Exception:
                ocr_state = {"installed": False, "verified": False, "model_version": None}
            model["installed"] = bool(ocr_state["installed"])
            model["version"] = ocr_state.get("model_version") or model["version"]
            model["verified"] = bool(ocr_state.get("verified"))
            model["storage_path"] = ocr_state.get("storage_path")
            model["installed_size_bytes"] = None
            model["ollama_service_status"] = "not_required"
        model["active_features"] = [
            feature
            for feature, active_id in active_by_feature.items()
            if active_id == model_id
        ]
        model["test_status"] = {
            feature: status
            for (tested_model, feature), status in latest_test.items()
            if tested_model == model_id
        }
        model["tested"] = any(
            status == "passed" for status in model["test_status"].values()
        )
        model["verified"] = (
            model["installed"] if model["install_method"] == "ollama"
            else model.get("verified", False) if model["install_method"] == "manual_optional_dependency"
            else model["install_method"] == "bundled"
        )
        model["loaded"] = (
            (
                any(
                    row.get("name") == model.get("ollama_tag")
                    for row in snapshot["running"]
                )
                if snapshot["running"] is not None
                else None
            )
            if model.get("ollama_tag")
            else False
        )
        model["loaded_status"] = (
            snapshot["running_status"] if model.get("ollama_tag") else "not_applicable"
        )
        model["downloaded_locally"] = model["installed"]
        model["recommendation_status"] = (
            "baseline" if model_id == "resumeai:tfidf-baseline" else "optional"
        )
        model["hardware_compatibility"] = "unknown"
        result.append(model)
    hardware = hardware_snapshot(snapshot)
    for model in result:
        required = model.get("minimum_ram_bytes")
        if required is not None and hardware["ram_total_bytes"] is not None:
            model["hardware_compatibility"] = (
                "compatible"
                if hardware["ram_total_bytes"] >= required
                else "insufficient_resources"
            )
            model["hardware_reason"] = (
                "Compared physical RAM with an estimated minimum; activation separately checks currently available RAM."
            )
        elif model["install_method"] == "bundled":
            model["hardware_compatibility"] = "compatible"
            model["hardware_reason"] = (
                "Uses the existing CPU based scikit-learn implementation."
            )
        else:
            model["hardware_reason"] = (
                "Required memory metrics are unavailable or the requirement is an estimate."
            )
        estimated_size = model.get("size_bytes")
        model_store_free = hardware["ollama_model_store_available_bytes"]
        if (
            model["install_method"] == "ollama"
            and estimated_size
            and model_store_free is not None
        ):
            model["disk_compatibility"] = (
                "compatible"
                if model_store_free >= int(estimated_size * 1.2)
                else "insufficient_disk"
            )
            model["disk_reason"] = (
                "Compared available storage with the catalog size estimate plus 20% working headroom."
            )
        else:
            model["disk_compatibility"] = (
                "unknown" if model["install_method"] == "ollama" else "not_applicable"
            )
            model["disk_reason"] = (
                "No installable model size or storage metric is available."
            )
        if model["install_method"] != "ollama":
            model["compatibility_status"] = (
                "compatible" if model["install_method"] == "bundled" else "unknown"
            )
        elif (
            hardware["ram_total_bytes"] is None
            or model["disk_compatibility"] == "unknown"
        ):
            model["compatibility_status"] = "unknown"
        elif required and hardware["ram_total_bytes"] < required:
            model["compatibility_status"] = "insufficient_ram"
        elif model["disk_compatibility"] == "insufficient_disk":
            model["compatibility_status"] = "insufficient_disk"
        elif hardware["ollama_status"] != "healthy":
            model["compatibility_status"] = "unsupported_runtime"
        elif (
            required
            and hardware["ram_available_bytes"] is not None
            and hardware["ram_available_bytes"] < required
        ):
            model["compatibility_status"] = "compatible_with_limitations"
        elif (
            model.get("minimum_vram_bytes")
            and hardware["vram_available_bytes"] is not None
            and hardware["vram_available_bytes"] < model["minimum_vram_bytes"]
        ):
            model["compatibility_status"] = "cpu_recommended"
        else:
            model["compatibility_status"] = "compatible"
    return result


def model_task_dict(task: ModelInstallTask) -> dict[str, Any]:
    return {
        "task_id": str(task.id),
        "model_id": task.model_id,
        "status": task.status,
        "progress_percent": task.progress_percent,
        "downloaded_bytes": task.downloaded_bytes,
        "total_bytes": task.total_bytes,
        "speed_bytes_per_second": task.speed_bytes_per_second,
        "message": task.message,
        "error_message": task.error_message,
        "created_at": task.created_at.isoformat(),
        "updated_at": task.updated_at.isoformat(),
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "estimated_remaining_seconds": round(
            (task.total_bytes - task.downloaded_bytes) / task.speed_bytes_per_second
        )
        if task.total_bytes
        and task.downloaded_bytes is not None
        and task.speed_bytes_per_second
        and task.speed_bytes_per_second > 0
        else None,
        "stage": task.status,
    }


def active_ollama_configuration(
    session: Session, feature: str
) -> dict[str, Any] | None:
    setting = session.get(ModelFeatureSetting, feature)
    if setting is None or not setting.enabled or setting.model_id not in CATALOG:
        return None
    model = CATALOG[setting.model_id]
    if model["install_method"] != "ollama":
        return None
    options = dict(setting.configuration or {})
    return {
        "base_url": settings.ollama_base_url.rstrip("/"),
        "model": model["ollama_tag"],
        "temperature": options.get("temperature", 0.0),
        "context_length": options.get("context_length", 4096),
        "timeout_seconds": options.get("timeout_seconds", 180),
        "keep_alive_seconds": options.get("keep_alive_seconds", 300),
        "max_concurrent_requests": options.get("max_concurrent_requests", 1),
        "execution_mode": options.get("execution_mode", "auto"),
    }


def active_embedding_configuration(session: Session) -> dict[str, Any] | None:
    configuration = active_ollama_configuration(session, "semantic_matching")
    if configuration is None:
        return None
    snapshot = ollama_snapshot()
    model_record = snapshot["installed"].get(configuration["model"], {})
    return {
        **configuration,
        "model_id": session.get(ModelFeatureSetting, "semantic_matching").model_id,
        "model_version": model_record.get("digest"),
        "provider_status": snapshot["status"],
        "semantic_threshold": (
            session.get(ModelFeatureSetting, "semantic_matching").configuration or {}
        ).get("semantic_threshold", 0.72),
    }


def remove_ollama_model(model_id: str) -> None:
    model = CATALOG.get(model_id)
    if model is None or model["install_method"] != "ollama":
        raise ValueError("Model is not managed by Ollama")
    request = urllib.request.Request(
        settings.ollama_base_url.rstrip("/") + "/api/delete",
        data=json.dumps({"name": model["ollama_tag"]}).encode(),
        headers={"Content-Type": "application/json"},
        method="DELETE",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        if response.status < 200 or response.status >= 300:
            raise RuntimeError("Ollama did not remove the model")


def pull_model_task(task_id: UUID, model_id: str) -> None:
    task_session = SessionLocal()
    try:
        task = task_session.get(ModelInstallTask, task_id)
        if task is None or task.cancel_requested:
            return
        task.status = "downloading"
        task.message = "Connected to local Ollama; waiting for pull progress"
        task.updated_at = datetime.now(timezone.utc)
        task_session.commit()
    finally:
        task_session.close()

    base = settings.ollama_base_url.rstrip("/")
    body = json.dumps(
        {"name": CATALOG[model_id]["ollama_tag"], "stream": True}
    ).encode()
    request = urllib.request.Request(
        base + "/api/pull",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    previous_bytes = 0
    previous_time = time.monotonic()
    layer_progress: dict[str, tuple[int, int]] = {}
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            for raw_line in response:
                with SessionLocal() as session:
                    task = session.get(ModelInstallTask, task_id)
                    if task is None or task.cancel_requested:
                        if task:
                            task.status = "cancelled"
                            task.message = "Cancelled by administrator; Ollama may retain shared downloaded layers."
                            task.completed_at = datetime.now(timezone.utc)
                            session.commit()
                        return
                if not raw_line.strip():
                    continue
                update = json.loads(raw_line)
                status_text = str(update.get("status", "Downloading model"))[:200]
                completed = update.get("completed")
                total = update.get("total")
                now = time.monotonic()
                speed = None
                if isinstance(completed, int) and isinstance(total, int) and total > 0:
                    layer = str(update.get("digest") or status_text)
                    old_completed = layer_progress.get(layer, (total, 0))[1]
                    layer_progress[layer] = (total, max(old_completed, completed))
                    aggregate_total = sum(value[0] for value in layer_progress.values())
                    aggregate_completed = sum(
                        value[1] for value in layer_progress.values()
                    )
                    if now > previous_time:
                        speed = max(0, aggregate_completed - previous_bytes) / (
                            now - previous_time
                        )
                        previous_bytes, previous_time = aggregate_completed, now
                    completed, total = aggregate_completed, aggregate_total
                if update.get("error"):
                    raise RuntimeError(str(update["error"])[:240])
                done = status_text.casefold() == "success"
                if done:
                    verified = ollama_snapshot()
                    if (
                        verified["status"] != "healthy"
                        or CATALOG[model_id]["ollama_tag"] not in verified["installed"]
                    ):
                        raise RuntimeError(
                            "Ollama reported success but did not list the model as installed."
                        )
                    status, progress = "completed", 100.0
                elif "verif" in status_text.casefold():
                    status, progress = "verifying", None
                elif (
                    isinstance(completed, int) and isinstance(total, int) and total > 0
                ):
                    status, progress = "downloading", round(100 * completed / total, 2)
                else:
                    status, progress = "installing", None
                with SessionLocal() as session:
                    task = session.get(ModelInstallTask, task_id)
                    if task:
                        task.status, task.progress_percent = status, progress
                        task.downloaded_bytes = (
                            completed if isinstance(completed, int) else None
                        )
                        task.total_bytes = total if isinstance(total, int) else None
                        task.speed_bytes_per_second = speed
                        task.message = status_text
                        task.updated_at = datetime.now(timezone.utc)
                        if done:
                            task.completed_at = datetime.now(timezone.utc)
                        session.commit()
                if done:
                    return
        raise RuntimeError("Ollama closed the pull stream before reporting completion.")
    except Exception as exc:
        with SessionLocal() as session:
            task = session.get(ModelInstallTask, task_id)
            if task and task.status != "cancelled":
                task.status = "failed"
                task.error_message = f"Model installation failed ({type(exc).__name__}). Check local Ollama logs."
                task.message = "Installation failed"
                task.completed_at = datetime.now(timezone.utc)
                task.updated_at = task.completed_at
                session.commit()

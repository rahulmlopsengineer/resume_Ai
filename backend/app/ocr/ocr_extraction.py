"""Page-aware PDF extraction that falls back to OCR only where needed."""

from pathlib import Path
import multiprocessing
from queue import Empty
import threading
import time
from typing import Any

from pypdf import PdfReader

from app.core.config import settings
from app.ingestion.parser import DocumentParseError, PageText
from app.ocr.document_detector import route_pdf_pages
from app.ocr.liteparse_service import LiteParseResult
from app.ocr.ocria_provider import OCRiaNanoProvider

_OCR_SEMAPHORE = threading.BoundedSemaphore(1)


def extract_pdf_pages(path: str | Path) -> tuple[str, list[PageText], str, list[str], dict[str, Any]]:
    reader = PdfReader(str(path), strict=True)
    if reader.is_encrypted:
        raise DocumentParseError("ENCRYPTED_PDF", "Encrypted PDFs are not supported.")
    if len(reader.pages) > settings.max_document_pages:
        raise DocumentParseError("DOCUMENT_TOO_MANY_PAGES", "The document exceeds the configured page limit.")

    original = [(page.extract_text() or "").replace("\x00", "") for page in reader.pages]
    routes = route_pdf_pages(original)
    ocr_numbers = [route.page_number for route in routes if route.use_ocr]
    page_text = list(original)
    page_providers = ["pypdf" for _ in original]
    metadata: dict[str, Any] = {
        "provider": "pypdf",
        "provider_version": None,
        "model_version": None,
        "ocr_pages": [],
        "resource_usage": None,
        "processed_at": None,
    }
    warnings: list[str] = []
    by_number = {}

    if ocr_numbers:
        acquired = _OCR_SEMAPHORE.acquire(timeout=settings.ocr_queue_wait_timeout_seconds)
        if not acquired:
            raise DocumentParseError("OCR_CAPACITY_TIMEOUT", "The local OCR worker is busy.")
        try:
            result, resource_usage = _run_ocr_with_timeout(path, ocr_numbers)
        except ImportError as exc:
            raise DocumentParseError("OCR_MODEL_UNAVAILABLE", "LiteParse or OCRia-nano is not installed.") from exc
        except DocumentParseError:
            raise
        except Exception as exc:
            raise DocumentParseError("OCR_BACKEND_FAILED", "The configured local OCR backend could not process this PDF.") from exc
        finally:
            _OCR_SEMAPHORE.release()

        by_number = {page.page_number: page for page in result.pages}
        metadata.update({
            "provider": OCRiaNanoProvider.provider_id,
            "provider_version": result.package_version,
            "model_version": ocr_model_version(),
            "ocr_pages": ocr_numbers,
            "processed_at": _utc_now(),
            "resource_usage": resource_usage,
        })
        if result.page_errors:
            warnings.append("PARTIAL_PAGE_EXTRACTION")
        for page_number in ocr_numbers:
            page = by_number.get(page_number)
            if page is None or not page.text:
                warnings.append("OCR_PAGE_NO_TEXT")
                continue
            page_text[page_number - 1] = page.text
            page_providers[page_number - 1] = OCRiaNanoProvider.provider_id

    pages = [
        PageText(
            number,
            text,
            page_providers[number - 1],
            metadata["model_version"] if page_providers[number - 1] != "pypdf" else None,
            by_number[number].confidence if number in by_number and page_providers[number - 1] != "pypdf" else None,
        )
        for number, text in enumerate(page_text, start=1)
    ]
    combined = "\n\n".join(item.text for item in pages).strip()
    if not combined:
        warnings.append("NO_EXTRACTABLE_TEXT")
        status = "scanned_or_empty"
    elif any(not item.text.strip() for item in pages):
        status = "partial"
    else:
        status = "completed"
    metadata["processed_at"] = metadata["processed_at"] or _utc_now()
    metadata["provider"] = "mixed" if len(set(page_providers)) > 1 else (page_providers[0] if page_providers else "pypdf")
    metadata["page_providers"] = page_providers
    return combined, pages, status, warnings, metadata


def _resource_snapshot() -> dict[str, float | int | None]:
    try:
        import psutil  # type: ignore[import-not-found]

        process = psutil.Process()
        cpu_times = process.cpu_times()
        return {
            "cpu_percent": float(process.cpu_percent(interval=0.05)),
            "cpu_time_seconds": float(cpu_times.user + cpu_times.system),
            "rss_bytes": int(process.memory_info().rss),
        }
    except (ImportError, OSError):
        return {"cpu_percent": None, "cpu_time_seconds": None, "rss_bytes": None}


def _ocr_subprocess_entry(path: str, page_numbers: list[int], output_queue) -> None:
    """Child process boundary allows a stuck native parser to be terminated."""
    started = time.monotonic()
    before = _resource_snapshot()
    try:
        result = OCRiaNanoProvider().extract_pages(path, page_numbers)
        after = _resource_snapshot()
        output_queue.put(("ok", result, {
            "duration_ms": int((time.monotonic() - started) * 1000),
            "cpu_percent_observed": after.get("cpu_percent"),
            "cpu_time_seconds_delta": _delta(before.get("cpu_time_seconds"), after.get("cpu_time_seconds")),
            "rss_bytes_delta": _delta(before.get("rss_bytes"), after.get("rss_bytes")),
        }))
    except ImportError:
        output_queue.put(("missing_model", None, None))
    except Exception:
        # Do not send provider exception text, which could include local paths.
        output_queue.put(("failed", None, None))


def _run_ocr_with_timeout(path: str | Path, page_numbers: list[int]):
    from app.ocr.ocr_manager import model_status

    status = model_status()
    if not status["installed"]:
        raise DocumentParseError("OCR_MODEL_UNAVAILABLE", "LiteParse or OCRia-nano is not installed and verified.")
    context = multiprocessing.get_context("spawn")
    output_queue = context.Queue(maxsize=1)
    process = context.Process(
        target=_ocr_subprocess_entry,
        args=(str(path), page_numbers, output_queue),
        name="resumeai-ocria",
    )
    try:
        process.start()
        process.join(settings.ocr_processing_timeout_seconds)
        if process.is_alive():
            process.terminate()
            process.join(5)
            if process.is_alive() and hasattr(process, "kill"):
                process.kill()
                process.join(5)
            raise DocumentParseError("OCR_PROCESSING_TIMEOUT", "Local OCR exceeded its processing time limit and was stopped.")
        try:
            outcome, result, resource_usage = output_queue.get(timeout=2)
        except Empty as exc:
            raise DocumentParseError("OCR_BACKEND_FAILED", "The local OCR worker stopped without returning a result.") from exc
    finally:
        output_queue.cancel_join_thread()
        output_queue.close()
        if process.pid is not None:
            process.close()
    if outcome == "missing_model":
        raise DocumentParseError("OCR_MODEL_UNAVAILABLE", "LiteParse or OCRia-nano is not installed.")
    if outcome != "ok" or not isinstance(result, LiteParseResult):
        raise DocumentParseError("OCR_BACKEND_FAILED", "The configured local OCR backend could not process this PDF.")
    return result, resource_usage


def _delta(start: float | int | None, end: float | int | None) -> float | int | None:
    return end - start if start is not None and end is not None else None


def _utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def ocr_model_version() -> str | None:
    # Current LiteParse 2.23+ maps the ocria-nano package to model 1.5.
    try:
        from app.ocr.ocr_manager import model_status

        status = model_status()
        return status.get("model_version") if status.get("installed") else None
    except Exception:
        return None

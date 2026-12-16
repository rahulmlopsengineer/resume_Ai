from dataclasses import dataclass, field
from pathlib import Path
import time
from zipfile import BadZipFile, ZipFile

from docx import Document
from pypdf import PdfReader

from app.core.config import settings

PARSER_VERSION = "1.1.0"


@dataclass(frozen=True)
class PageText:
    page_number: int
    text: str
    extraction_provider: str = "pypdf"
    model_version: str | None = None
    confidence: float | None = None


@dataclass(frozen=True)
class ParseResult:
    document_type: str
    text: str
    pages: tuple[PageText, ...]
    status: str
    warnings: tuple[str, ...]
    parser_version: str
    processing_duration_ms: int
    extraction_metadata: dict[str, object] = field(default_factory=dict)


class DocumentParseError(ValueError):
    def __init__(self, code: str, safe_message: str):
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


def detect_document_type(data: bytes) -> str:
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        return "docx"
    raise DocumentParseError(
        "UNSUPPORTED_OR_INVALID_FILE",
        "File signature is not a supported PDF or DOCX document.",
    )


def parse_document(path: str | Path) -> ParseResult:
    started = time.monotonic()
    path = Path(path)
    try:
        with path.open("rb") as stream:
            signature = stream.read(8)
        kind = detect_document_type(signature)
        extraction_metadata: dict[str, object] = {}
        if kind == "pdf" and settings.resume_ocr_backend == "ocria-nano":
            try:
                from app.ocr.ocr_extraction import extract_pdf_pages

                result = extract_pdf_pages(path)
                extraction_metadata = result[4]
                result = result[:4]
            except DocumentParseError:
                raise
            except Exception as exc:
                raise DocumentParseError(
                    "OCR_BACKEND_FAILED",
                    "The configured local OCR backend could not process this PDF.",
                ) from exc
        elif kind == "pdf" and settings.resume_ocr_backend == "tesseract":
            try:
                result = _parse_pdf_liteparse(path)
            except ImportError:
                # Keep local extraction functional when the optional OCR extra is absent.
                result = _parse_pdf(path)
                result = (
                    result[0],
                    result[1],
                    result[2],
                    [*result[3], "OCR_BACKEND_UNAVAILABLE_LEGACY_FALLBACK"],
                )
            except Exception as exc:
                raise DocumentParseError(
                    "OCR_BACKEND_FAILED",
                    "The configured OCR backend could not process this PDF.",
                ) from exc
        else:
            result = _parse_pdf(path) if kind == "pdf" else _parse_docx(path)
        elapsed = int((time.monotonic() - started) * 1000)
        return ParseResult(
            kind,
            result[0],
            tuple(result[1]),
            result[2],
            tuple(result[3]),
            PARSER_VERSION,
            elapsed,
            extraction_metadata,
        )
    except DocumentParseError:
        raise
    except Exception as exc:
        code = "CORRUPT_PDF" if path.suffix.lower() == ".pdf" else "CORRUPT_DOCX"
        raise DocumentParseError(
            code, "The document could not be safely parsed."
        ) from exc


def _parse_pdf(path: Path) -> tuple[str, list[PageText], str, list[str]]:
    reader = PdfReader(str(path), strict=True)
    if reader.is_encrypted:
        raise DocumentParseError("ENCRYPTED_PDF", "Encrypted PDFs are not supported.")
    if len(reader.pages) > settings.max_document_pages:
        raise DocumentParseError(
            "DOCUMENT_TOO_MANY_PAGES", "The document exceeds the configured page limit."
        )
    pages = [
        PageText(i + 1, (page.extract_text() or "").replace("\x00", ""))
        for i, page in enumerate(reader.pages)
    ]
    text = "\n\n".join(page.text for page in pages).strip()
    warnings: list[str] = []
    if not text:
        warnings.append("NO_EXTRACTABLE_TEXT")
        return text, pages, "scanned_or_empty", warnings
    status = "completed"
    if len(text) < 40:
        warnings.append("LOW_TEXT_MAY_REQUIRE_OCR")
        status = "scanned_or_low_text"
    return text, pages, status, warnings


def _parse_pdf_liteparse(path: Path) -> tuple[str, list[PageText], str, list[str]]:
    """Use LiteParse with OCRia-nano/Tesseract when configured; never upload resumes."""
    from liteparse import LiteParse  # type: ignore[import-not-found]

    backend = settings.resume_ocr_backend
    parser = LiteParse(
        ocr_enabled=True,
        ocr_backend="ocria-nano" if backend == "ocria-nano" else "tesseract",
        max_pages=settings.max_document_pages,
        output_format="markdown",
        extract_images=False,
    )
    result = parser.parse(str(path))
    raw_pages = list(getattr(result, "pages", []) or [])
    pages: list[PageText] = []
    for index, page in enumerate(raw_pages, start=1):
        page_number = int(getattr(page, "page_num", index) or index)
        text_items = getattr(page, "text_items", []) or []
        page_text = "\n".join(
            str(getattr(item, "text", "") or "")
            for item in text_items
            if str(getattr(item, "text", "") or "").strip()
        )
        if not page_text and len(raw_pages) == 1:
            page_text = str(getattr(result, "text", "") or "")
        pages.append(PageText(page_number, page_text.replace("\x00", "")))
    text = str(getattr(result, "text", "") or "").strip()
    if not text:
        text = "\n\n".join(page.text for page in pages).strip()
    warnings: list[str] = []
    errors = list(getattr(result, "page_errors", []) or [])
    if errors:
        warnings.append("PARTIAL_PAGE_EXTRACTION")
    if not text:
        warnings.append("NO_EXTRACTABLE_TEXT")
        return text, pages, "scanned_or_empty", warnings
    return text, pages, "completed", warnings


def _parse_docx(path: Path) -> tuple[str, list[PageText], str, list[str]]:
    try:
        with ZipFile(path) as archive:
            infos = archive.infolist()
            total_size = sum(item.file_size for item in infos)
            if len(infos) > 5000 or total_size > settings.max_docx_uncompressed_bytes:
                raise DocumentParseError(
                    "DOCX_ARCHIVE_LIMIT", "The DOCX archive exceeds safety limits."
                )
            if any(
                item.file_size > 0 and item.file_size / max(item.compress_size, 1) > 200
                for item in infos
            ):
                raise DocumentParseError(
                    "DOCX_ARCHIVE_LIMIT", "The DOCX archive exceeds safety limits."
                )
            if "word/document.xml" not in archive.namelist():
                raise DocumentParseError(
                    "INVALID_DOCX", "The file is not a valid DOCX document."
                )
        document = Document(str(path))
        chunks: list[str] = []
        for paragraph in document.paragraphs:
            if paragraph.text.strip():
                chunks.append(paragraph.text)
        for table in document.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                if any(cells):
                    chunks.append(" | ".join(cells))
        text = "\n".join(chunks).strip()
        return (
            text,
            [PageText(1, text)] if text else [],
            "completed" if text else "empty",
            [] if text else ["NO_EXTRACTABLE_TEXT"],
        )
    except DocumentParseError:
        raise
    except (BadZipFile, OSError) as exc:
        raise DocumentParseError(
            "INVALID_DOCX", "The file is not a valid DOCX document."
        ) from exc

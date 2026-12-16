"""Thin lazy adapter around LiteParse's synchronous Python API."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.ocr.ocr_config import configure_model_directory


@dataclass(frozen=True)
class LiteParsePage:
    page_number: int
    text: str
    confidence: float | None = None


@dataclass(frozen=True)
class LiteParseResult:
    pages: tuple[LiteParsePage, ...]
    package_version: str | None
    page_errors: tuple[str, ...] = ()


def _page_text(page: Any) -> str:
    items = getattr(page, "text_items", None) or []
    text = "\n".join(
        str(getattr(item, "text", "") or "")
        for item in items
        if str(getattr(item, "text", "") or "").strip()
    )
    return text.replace("\x00", "").strip()


def parse_pages(path: str | Path, page_numbers: list[int]) -> LiteParseResult:
    if not page_numbers:
        return LiteParseResult((), package_version())
    configure_model_directory()
    from liteparse import LiteParse  # type: ignore[import-not-found]

    parser = LiteParse(
        ocr_enabled=True,
        ocr_backend="ocria-nano",
        target_pages=",".join(str(number) for number in page_numbers),
        output_format="markdown",
        extract_images=False,
        max_pages=max(page_numbers),
    )
    result = parser.parse(str(path))
    parsed: list[LiteParsePage] = []
    for page in getattr(result, "pages", []) or []:
        raw_number = getattr(page, "page_num", None)
        if raw_number is None:
            # Target-page parsing must retain source page numbering. Do not
            # fabricate a page number if the provider does not supply it.
            continue
        confidence = getattr(page, "confidence", None)
        parsed.append(
            LiteParsePage(
                page_number=int(raw_number),
                text=_page_text(page),
                confidence=float(confidence) if confidence is not None else None,
            )
        )
    errors = tuple(str(error)[:120] for error in getattr(result, "page_errors", []) or [])
    return LiteParseResult(tuple(parsed), package_version(), errors)


def package_version() -> str | None:
    try:
        from importlib.metadata import PackageNotFoundError, version

        try:
            return version("liteparse")
        except PackageNotFoundError:
            return None
    except ImportError:
        return None

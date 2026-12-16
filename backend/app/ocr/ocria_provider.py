"""OCRia-nano provider adapter with no remote processing path."""

from pathlib import Path

from app.ocr.liteparse_service import LiteParseResult, parse_pages


class OCRiaNanoProvider:
    provider_id = "liteparse:ocria-nano"

    def extract_pages(self, document_path: str | Path, page_numbers: list[int]) -> LiteParseResult:
        return parse_pages(document_path, page_numbers)

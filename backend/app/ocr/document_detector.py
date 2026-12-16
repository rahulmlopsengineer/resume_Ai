"""Page-level routing between embedded text and local OCR."""

from dataclasses import dataclass

from app.core.config import settings


@dataclass(frozen=True)
class PageRoute:
    page_number: int
    embedded_text: str
    use_ocr: bool


def route_pdf_pages(page_texts: list[str]) -> list[PageRoute]:
    minimum = settings.ocr_minimum_page_text_chars
    return [
        PageRoute(index + 1, text, len(text.strip()) < minimum)
        for index, text in enumerate(page_texts)
    ]

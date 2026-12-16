"""OCR preparation interfaces; not invoked by the current resume parser."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class OCRPage:
    page_number: int
    text: str
    confidence: float | None = None


class OCRProvider(Protocol):
    provider_id: str

    def extract_pages(
        self, document_path: str, *, languages: tuple[str, ...] = ("eng",)
    ) -> list[OCRPage]: ...


class OCRUnavailable(RuntimeError):
    """Raised when an OCR adapter or trained language data is missing."""

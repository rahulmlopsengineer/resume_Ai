"""Optional, local embedding adapter and evidence-preserving semantic review hints."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Any, Protocol

import httpx

from app.matching.features import EMAIL, PHONE, matching_text
from app.matching.skills import SENSITIVE_LINE

EMBEDDING_ADAPTER_VERSION = "resumeai-embedding-adapter-v1"
DEFAULT_SEMANTIC_THRESHOLD = 0.72
MAX_PASSAGES_PER_RESUME = 80
MAX_PASSAGE_CHARACTERS = 1200
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")


class EmbeddingProvider(Protocol):
    provider: str
    model: str
    version: str | None

    def embed(self, texts: list[str]) -> list[list[float]]: ...


@dataclass(frozen=True)
class OllamaEmbeddingProvider:
    """Ollama's local `/api/embed` interface; no resume text leaves this host."""

    base_url: str
    model: str
    timeout_seconds: float = 180.0
    provider: str = "ollama_local"
    version: str | None = None

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        response = httpx.post(
            f"{self.base_url.rstrip('/')}/api/embed",
            json={"model": self.model, "input": texts},
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()
        vectors = payload.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise ValueError("Embedding provider returned an invalid vector count.")
        normalized: list[list[float]] = []
        for vector in vectors:
            if not isinstance(vector, list) or not vector:
                raise ValueError("Embedding provider returned an empty vector.")
            values = [float(item) for item in vector]
            if not all(math.isfinite(item) for item in values):
                raise ValueError("Embedding provider returned a non-finite value.")
            normalized.append(values)
        dimensions = len(normalized[0])
        if any(len(vector) != dimensions for vector in normalized):
            raise ValueError("Embedding provider returned inconsistent dimensions.")
        return normalized


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        return 0.0
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True)) / (
        left_norm * right_norm
    )


def _passages(page_data: list[dict[str, Any]], fallback_text: str) -> list[dict[str, Any]]:
    pages = page_data or ([{"page_number": None, "text": fallback_text}] if fallback_text else [])
    result: list[dict[str, Any]] = []
    for page in pages:
        text = str(page.get("text", ""))
        cursor = 0
        for paragraph in _PARAGRAPH_BREAK.split(text):
            paragraph_start = text.find(paragraph, cursor)
            if paragraph_start < 0:
                continue
            cursor = paragraph_start + len(paragraph)
            leading_whitespace = len(paragraph) - len(paragraph.lstrip())
            source_text = paragraph.strip()
            if not source_text or SENSITIVE_LINE.search(source_text):
                continue
            model_text = matching_text(source_text)
            if len(model_text) < 24:
                continue
            end = min(len(source_text), MAX_PASSAGE_CHARACTERS)
            source_excerpt = source_text[:end]
            result.append(
                {
                    "page_number": page.get("page_number"),
                    "start_offset": paragraph_start + leading_whitespace,
                    "end_offset": paragraph_start + leading_whitespace + end,
                    "excerpt": PHONE.sub("[redacted]", EMAIL.sub("[redacted]", source_excerpt)),
                    "model_text": model_text[:MAX_PASSAGE_CHARACTERS],
                    "evidence_type": "source_passage_for_recruiter_review",
                }
            )
            if len(result) >= MAX_PASSAGES_PER_RESUME:
                return result
    return result


def semantic_review_candidates(
    requirements: list[Any],
    page_data: list[dict[str, Any]],
    fallback_text: str,
    provider: EmbeddingProvider,
    *,
    threshold: float = DEFAULT_SEMANTIC_THRESHOLD,
) -> list[dict[str, Any]]:
    """Return unverified passage suggestions; never upgrades a requirement to matched."""
    passages = _passages(page_data, fallback_text)
    if not passages:
        return []
    safe_requirements = [
        requirement
        for requirement in requirements
        if not SENSITIVE_LINE.search(requirement.text)
        and matching_text(requirement.text).strip()
    ]
    if not safe_requirements:
        return []
    requirement_vectors = provider.embed(
        [matching_text(item.text) for item in safe_requirements]
    )
    passage_vectors = provider.embed([item["model_text"] for item in passages])
    if not requirement_vectors or not passage_vectors:
        return []

    suggestions = []
    for requirement, req_vector in zip(
        safe_requirements, requirement_vectors, strict=True
    ):
        ranked = sorted(
            (
                (_cosine(req_vector, passage_vector), index)
                for index, passage_vector in enumerate(passage_vectors)
            ),
            reverse=True,
        )
        if not ranked or ranked[0][0] < threshold:
            continue
        similarity, passage_index = ranked[0]
        passage = passages[passage_index]
        suggestions.append(
            {
                "requirement_id": str(requirement.id),
                "requirement_text": requirement.text,
                "kind": requirement.kind.value,
                "importance": int(requirement.importance or 1),
                "status": "needs_recruiter_review",
                "match_method": "semantic_embedding_candidate",
                "semantic_similarity": round(float(similarity), 6),
                "threshold": threshold,
                "uncertainty": "Threshold is uncalibrated; similarity is not qualification evidence.",
                "source_passage": {
                    key: value
                    for key, value in passage.items()
                    if key != "model_text"
                },
            }
        )
    return suggestions

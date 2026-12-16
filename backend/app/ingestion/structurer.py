"""Deterministic, evidence-linked resume JSON normalization.

This adapter organizes source text only. It does not infer dates, qualifications,
identity, or missing values and never sends resume content to an LLM.
"""

import re
from typing import Any

from app.matching.skills import (
    SECTION_HEADERS,
    SKILL_TAXONOMY_VERSION,
    extract_skill_mentions,
)

SCHEMA_VERSION = "resumeai-resume-v1"
PARSER_NAME = "resumeai-section-adapter-v1"
_HEADER = {
    key: "work_experience" if value == "professional_experience" else value
    for key, value in SECTION_HEADERS.items()
}
_HEADER.update(
    {
        "internship": "internships",
        "internships": "internships",
        "internship experience": "internships",
        "work history": "work_experience",
        "academic projects": "projects",
        "personal projects": "projects",
        "languages": "languages",
    }
)
_LINE = re.compile(r"^\s{0,3}(?:#{1,3}\s*)?([^|]{1,60}?)(?:\s*[:|])?\s*$")


def normalize_resume(
    page_data: list[dict[str, Any]],
    fallback_text: str = "",
    page_count: int = 0,
    parser_version: str = "unknown",
    processing_status: str = "completed",
) -> dict[str, Any]:
    pages = page_data or (
        [{"page_number": None, "text": fallback_text}] if fallback_text else []
    )
    section_items: dict[str, list[dict[str, Any]]] = {
        "skills": [],
        "education": [],
        "work_experience": [],
        "internships": [],
        "projects": [],
        "certifications": [],
        "languages": [],
    }
    for page in pages:
        page_num = page.get("page_number")
        current: str | None = None
        for line in str(page.get("text", "")).splitlines():
            match = _LINE.match(line)
            heading = match.group(1).strip().strip("*-_ ").casefold() if match else ""
            normalized = _HEADER.get(heading)
            if normalized:
                current = normalized
                continue
            content = line.strip()
            if current and content:
                section_items[current].append(
                    {
                        "text": content,
                        "page_number": page_num,
                        "evidence_status": "source_text",
                    }
                )

    # Skills use the same page-aware, sensitive-line-filtering taxonomy as matching.
    skills = extract_skill_mentions(pages, fallback_text)
    skill_items = [
        {
            "canonical_name": name,
            "taxonomy_version": SKILL_TAXONOMY_VERSION,
            "evidence": [
                {
                    "source_text": hit["excerpt"],
                    "page_number": hit["page_number"],
                    "start_offset": hit["start_offset"],
                    "end_offset": hit["end_offset"],
                    "matched_text": hit["matched_text"],
                    "section": hit["section"],
                }
                for hit in hits
            ],
        }
        for name, hits in skills.items()
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        "candidate_id": None,
        "document_id": None,
        "personal_information": None,
        "skills": skill_items,
        "education": section_items["education"],
        "work_experience": section_items["work_experience"],
        "internships": section_items["internships"],
        "projects": section_items["projects"],
        "certifications": section_items["certifications"],
        "languages": section_items["languages"],
        "extraction_metadata": {
            "parser": PARSER_NAME,
            "parser_version": parser_version,
            "processing_status": processing_status,
            "page_count": page_count or len(pages),
            "skill_taxonomy_version": SKILL_TAXONOMY_VERSION,
        },
        "evidence": [
            {
                "source_text": item["text"],
                "page_number": item["page_number"],
                "section": section,
            }
            for section, items in section_items.items()
            for item in items
        ],
    }

import re
from typing import Any

from app.matching.skills import SENSITIVE_LINE, extract_skill_mentions, skills_in_text

FEATURE_VERSION = "requirement-evidence-cdm-v2"

SENSITIVE_OR_CONTACT_LINE = SENSITIVE_LINE
EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
PHONE = re.compile(r"(?<!\w)(?:\+\d{1,3}[ .()-]?)?(?:\d[ .()-]?){9,14}\d(?!\w)")


def matching_text(text: str) -> str:
    """Exclude contact details and explicit sensitive-attribute lines from lexical features."""
    kept = []
    for line in text.splitlines():
        if SENSITIVE_OR_CONTACT_LINE.search(line):
            continue
        line = EMAIL.sub(" ", line)
        line = PHONE.sub(" ", line)
        kept.append(line)
    return "\n".join(kept).strip()


def analyze_requirements(
    requirements: list[Any],
    page_data: list[dict[str, Any]],
    cleaned_text: str,
    text_available: bool,
    skill_mentions: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    # Re-extract from the versioned source pages so polarity-aware evidence is
    # applied even to resumes whose persisted CDM predates this feature.
    all_mentions = extract_skill_mentions(page_data, cleaned_text)
    mentions = {
        skill: [item for item in values if item.get("polarity") != "negative"]
        for skill, values in all_mentions.items()
    }
    mentions = {skill: values for skill, values in mentions.items() if values}
    negative_mentions = {
        skill: [item for item in values if item.get("polarity") == "negative"]
        for skill, values in all_mentions.items()
    }
    negative_mentions = {skill: values for skill, values in negative_mentions.items() if values}
    matched: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    by_kind: dict[str, list[tuple[int, float]]] = {"required": [], "preferred": []}
    not_evaluable = 0
    blocked_sensitive = 0

    for requirement in requirements:
        req_id = str(requirement.id)
        text = requirement.text.strip()
        kind = requirement.kind.value
        importance = int(requirement.importance or 1)
        terms = skills_in_text(text)
        if SENSITIVE_OR_CONTACT_LINE.search(text):
            blocked_sensitive += 1
            unresolved.append(
                {
                    "requirement_id": req_id,
                    "text": text,
                    "kind": kind,
                    "importance": importance,
                    "status": "blocked_sensitive_requirement",
                    "skills": [],
                    "evidence": [],
                    "reason": "Requirements referencing protected or personal attributes are excluded from matching.",
                }
            )
            continue
        if not text_available:
            item = {
                "requirement_id": req_id,
                "text": text,
                "kind": kind,
                "importance": importance,
                "status": "unavailable",
                "skills": [],
                "evidence": [],
            }
            unresolved.append(item)
            continue

        if terms:
            covered = [term for term in terms if mentions.get(term)]
            missing = [term for term in terms if not mentions.get(term)]
            coverage = len(covered) / len(terms)
            status = (
                "matched"
                if not missing
                else ("partially_matched" if covered else "unresolved")
            )
            evidence = [
                {"skill": term, **mention}
                for term in covered
                for mention in mentions.get(term, [])[:3]
            ]
            negative_evidence = [
                {"skill": term, **mention}
                for term in terms
                for mention in negative_mentions.get(term, [])[:3]
            ]
            item = {
                "requirement_id": req_id,
                "text": text,
                "kind": kind,
                "importance": importance,
                "status": status,
                "skills": terms,
                "covered_skills": covered,
                "unresolved_skills": missing,
                "coverage_basis": "explicit_skill_mentions",
                "evidence": evidence,
            }
            if negative_evidence:
                item["negative_evidence"] = negative_evidence
                item["review_note"] = "The resume also contains negated wording for this skill; verify the full context manually."
            by_kind.setdefault(kind, []).append((importance, coverage))
            (matched if status == "matched" else unresolved).append(item)
            continue

        literal = matching_text(text).casefold()
        haystack = matching_text(cleaned_text).casefold()
        if literal and literal in haystack:
            evidence = []
            for page in page_data or [{"page_number": None, "text": cleaned_text}]:
                page_text = str(page.get("text", ""))
                cursor = 0
                for line in page_text.splitlines(keepends=True):
                    if not SENSITIVE_OR_CONTACT_LINE.search(line):
                        position = line.casefold().find(literal)
                        if position >= 0:
                            start = cursor + position
                            excerpt = page_text[
                                max(0, start - 90) : min(
                                    len(page_text), start + len(text) + 90
                                )
                            ]
                            evidence.append(
                                {
                                    "page_number": page.get("page_number"),
                                    "start_offset": start,
                                    "end_offset": start + len(text),
                                    "excerpt": EMAIL.sub(
                                        "[redacted]", PHONE.sub("[redacted]", excerpt)
                                    ),
                                    "evidence_type": "literal_phrase_mentioned",
                                }
                            )
                    cursor += len(line)
            item = {
                "requirement_id": req_id,
                "text": text,
                "kind": kind,
                "importance": importance,
                "status": "matched",
                "skills": [],
                "coverage_basis": "literal_phrase_mention",
                "evidence": evidence,
            }
            # Literal phrase matching is retained as a result but excluded from skill coverage.
            matched.append(item)
        else:
            not_evaluable += 1
            unresolved.append(
                {
                    "requirement_id": req_id,
                    "text": text,
                    "kind": kind,
                    "importance": importance,
                    "status": "not_evaluable",
                    "skills": [],
                    "evidence": [],
                    "reason": "No configured skill term was found; this baseline does not infer qualifications.",
                }
            )

    def weighted_coverage(rows: list[tuple[int, float]]) -> float | None:
        denominator = sum(weight for weight, _ in rows)
        return (
            round(sum(weight * ratio for weight, ratio in rows) / denominator, 6)
            if denominator
            else None
        )

    return {
        "matched_requirements": matched,
        "unresolved_requirements": unresolved,
        "required_skill_coverage": weighted_coverage(by_kind.get("required", []))
        if text_available
        else None,
        "preferred_skill_coverage": weighted_coverage(by_kind.get("preferred", []))
        if text_available
        else None,
        "required_skill_requirements_evaluable": len(by_kind.get("required", []))
        if text_available
        else 0,
        "preferred_skill_requirements_evaluable": len(by_kind.get("preferred", []))
        if text_available
        else 0,
        "requirements_not_evaluable": not_evaluable,
        "requirements_blocked_sensitive": blocked_sensitive,
        "skill_evidence": mentions if text_available else {},
        "negative_skill_evidence": negative_mentions if text_available else {},
        "interpretation": "Coverage measures explicit mentions only. It does not measure skill mastery, years of experience, or candidate quality.",
    }

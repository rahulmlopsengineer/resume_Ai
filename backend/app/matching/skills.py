import re
from typing import Any


# This starter taxonomy is deliberately small and editable. A mention is evidence
# that a term occurs, not evidence of proficiency or mastery.
SKILL_TAXONOMY_VERSION = "resumeai-skills-v3"
SKILL_TAXONOMY: dict[str, tuple[str, ...]] = {
    "python": ("python",),
    "java": ("java",),
    "javascript": ("javascript", "js", "ecmascript"),
    "typescript": ("typescript", "ts"),
    "c++": ("c++",),
    "c#": ("c#", "c sharp"),
    "sql": ("sql", "structured query language"),
    "postgresql": ("postgresql", "postgres", "psql"),
    "mysql": ("mysql",),
    "mongodb": ("mongodb", "mongo db"),
    "aws": ("aws", "amazon web services"),
    "azure": ("azure", "microsoft azure"),
    "gcp": ("gcp", "google cloud platform"),
    "docker": ("docker",),
    "kubernetes": ("kubernetes", "k8s"),
    "airflow": ("airflow", "apache airflow"),
    "pytorch": ("pytorch", "py torch"),
    "tensorflow": ("tensorflow", "tensor flow"),
    "react": ("react", "react.js", "reactjs"),
    "rest_api": (
        "rest api",
        "restful api",
        "rest api development",
        "restful api design",
    ),
    "nlp": ("nlp", "natural language processing"),
    "ci/cd": (
        "ci/cd",
        "continuous integration and deployment",
        "continuous integration/continuous deployment",
    ),
    "node.js": ("node.js", "nodejs"),
    "git": ("git",),
    "linux": ("linux",),
    "excel": ("excel", "microsoft excel"),
}

SECTION_HEADERS = {
    "skills": "skills",
    "technical skills": "skills",
    "experience": "professional_experience",
    "work experience": "professional_experience",
    "professional experience": "professional_experience",
    "employment": "professional_experience",
    "projects": "projects",
    "project experience": "projects",
    "education": "education",
    "certifications": "certifications",
    "certificates": "certifications",
}
SENSITIVE_LINE = re.compile(
    r"\b(email|e-mail|phone|mobile|telephone|address|location|postal code|zip code|date of birth|birth date|dob|age|young|old|gender|gender identity|sex|male|female|woman|women|man|men|marital status|family status|pregnancy|pregnant|nationality|citizenship|immigration status|country of origin|religion|religious affiliation|caste|race|ethnicity|sexual orientation|disability|medical condition|veteran status|protected veteran|photo|pronouns|native language)\b",
    re.IGNORECASE,
)
PRIVATE_DATA = re.compile(
    r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b|(?<!\w)(?:\+\d{1,3}[ .()-]?)?(?:\d[ .()-]?){9,14}\d(?!\w)",
    re.IGNORECASE,
)
NEGATION_CUE = re.compile(
    r"\b(?:no\s+(?:(?:prior|practical|professional|hands-on)\s+)?experience\s+(?:with|in)|"
    r"without\s+(?:any\s+)?experience\s+(?:with|in)|"
    r"not\s+(?:familiar|experienced|proficient|skilled|comfortable)\s+(?:with|in)|"
    r"never\s+(?:used|worked\s+with|implemented)|"
    r"(?:do|does|did)\s+not\s+(?:use|know|work\s+with)|"
    r"haven't\s+used|hasn't\s+used|have\s+no\s+experience\s+(?:with|in))\b",
    re.IGNORECASE,
)


def _positions(text: str, alias: str):
    pattern = re.compile(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", re.IGNORECASE)
    return pattern.finditer(text)


def _section_for_offset(text: str, offset: int) -> str:
    section = "unclear"
    for line in text[:offset].splitlines():
        heading = line.strip().strip("#*: -").casefold()
        if heading in SECTION_HEADERS:
            section = SECTION_HEADERS[heading]
    return section


def extract_skill_mentions(
    page_data: list[dict[str, Any]], fallback_text: str = ""
) -> dict[str, list[dict[str, Any]]]:
    """Find phrase-aware taxonomy mentions and retain page/offset evidence."""
    pages = page_data or (
        [{"page_number": None, "text": fallback_text}] if fallback_text else []
    )
    found: dict[str, list[dict[str, Any]]] = {}
    for page in pages:
        text = str(page.get("text", ""))
        if not text:
            continue
        line_offsets: list[tuple[int, str]] = []
        cursor = 0
        for line in text.splitlines(keepends=True):
            if not SENSITIVE_LINE.search(line):
                line_offsets.append((cursor, line))
            cursor += len(line)
        for canonical, aliases in SKILL_TAXONOMY.items():
            mentions = found.setdefault(canonical, [])
            for alias in aliases:
                for line_offset, line in line_offsets:
                    for match in _positions(line, alias):
                        local_start, local_end = match.span()
                        start, end = line_offset + local_start, line_offset + local_end
                        left, right = max(0, start - 90), min(len(text), end + 90)
                        excerpt = "\n".join(
                            line
                            for line in text[left:right].splitlines()
                            if not SENSITIVE_LINE.search(line)
                        )
                        excerpt = PRIVATE_DATA.sub("[redacted]", excerpt).strip()
                        # Negation is deliberately conservative: only an explicit
                        # cue in the same sentence/clause marks a mention negative.
                        clause_start = max(
                            (text.rfind(mark, 0, start) + 1 for mark in (".", "!", "?", ";", "\n")),
                            default=0,
                        )
                        prefix = text[clause_start:start]
                        polarity = (
                            "negative"
                            if NEGATION_CUE.search(prefix)
                            and not re.search(r"\bbut\b", prefix, re.IGNORECASE)
                            else "positive"
                        )
                        mentions.append(
                            {
                                "page_number": page.get("page_number"),
                                "start_offset": start,
                                "end_offset": end,
                                "matched_text": match.group(0),
                                "excerpt": excerpt,
                                "section": _section_for_offset(text, start),
                                "evidence_type": "skill_mentioned",
                                "polarity": polarity,
                            }
                        )
            # Avoid returning repeated alias hits for the same span.
            unique: dict[tuple[Any, int, int], dict[str, Any]] = {}
            for mention in mentions:
                unique[
                    (
                        mention["page_number"],
                        mention["start_offset"],
                        mention["end_offset"],
                    )
                ] = mention
            found[canonical] = list(unique.values())[:10]
    return {skill: mentions for skill, mentions in found.items() if mentions}


def skills_in_text(text: str) -> list[str]:
    """Return canonical taxonomy terms explicitly mentioned in text."""
    return [
        canonical
        for canonical, aliases in SKILL_TAXONOMY.items()
        if any(next(_positions(text, alias), None) is not None for alias in aliases)
    ]

"""Safe recruiter request interpretation; this service never sees resume text."""

import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.core.config import settings
from app.matching.skills import SENSITIVE_LINE, SKILL_TAXONOMY

PROMPT_VERSION = "resumeai-recruiter-filter-interpreter-v1"
MASTER_PROMPT = (
    Path(__file__).parent.parent / "prompts" / "recruiter_filter_interpreter_v1.txt"
).read_text(encoding="utf-8")
SORT_FIELDS = {
    "required_skill_coverage": "required_coverage",
    "preferred_skill_coverage": "preferred_coverage",
    "tfidf_similarity": "lexical_similarity",
    "analysis_date": "analysis_date",
    "processing_status": "processing_status",
    "internship_evidence": "internship_evidence",
}
ALIASES = {
    alias.casefold(): canonical
    for canonical, values in SKILL_TAXONOMY.items()
    for alias in (canonical, *values)
}
UNSUPPORTED_TERMS = (
    "machine learning",
    "ml",
    "natural language processing",
    "nlp",
    "cloud computing",
    "angular",
    "react native",
    "vue",
)


class SortCriterion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str
    direction: str = "desc"

    @field_validator("field")
    @classmethod
    def supported_field(cls, value: str) -> str:
        if value not in SORT_FIELDS:
            raise ValueError("Unsupported sort field")
        return value

    @field_validator("direction")
    @classmethod
    def supported_direction(cls, value: str) -> str:
        if value not in {"asc", "desc"}:
            raise ValueError("Sort direction must be asc or desc")
        return value


class ExperienceConditions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    minimum_years: float | None = Field(default=None, ge=0, le=60)
    internship_required: bool | None = None
    internship_preferred: bool | None = None


class FilterCriteria(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: str
    required_skills: list[str] = Field(default_factory=list, max_length=30)
    preferred_skills: list[str] = Field(default_factory=list, max_length=30)
    excluded_skills: list[str] = Field(default_factory=list, max_length=30)
    unresolved_terms: list[str] = Field(default_factory=list, max_length=20)
    experience_conditions: ExperienceConditions = Field(
        default_factory=ExperienceConditions
    )
    education_conditions: list[str] = Field(default_factory=list, max_length=10)
    certification_conditions: list[str] = Field(default_factory=list, max_length=10)
    project_conditions: list[str] = Field(default_factory=list, max_length=10)
    evidence_conditions: list[
        Literal[
            "professional_experience",
            "internships",
            "projects",
            "education",
            "certifications",
        ]
    ] = Field(default_factory=list, max_length=5)
    sorting: list[SortCriterion] = Field(default_factory=list, max_length=4)
    clarification_questions: list[str] = Field(default_factory=list, max_length=5)
    manual_review_notes: list[str] = Field(default_factory=list, max_length=5)
    filters_version: str = "1.0"

    @field_validator("required_skills", "preferred_skills", "excluded_skills")
    @classmethod
    def taxonomy_only(cls, values: list[str]) -> list[str]:
        normalized = []
        for item in values:
            canonical = ALIASES.get(item.strip().casefold())
            if canonical is None:
                # Keep the raw term long enough for the interpreter to mark it
                # unresolved and ask the recruiter to clarify it.
                canonical = item.strip()
            if canonical not in normalized:
                normalized.append(canonical)
        return normalized


class ChatTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str
    content: str = Field(min_length=1, max_length=2000)

    @field_validator("role")
    @classmethod
    def recruiter_or_assistant(cls, value: str) -> str:
        if value not in {"user", "assistant"}:
            raise ValueError("Chat history role is invalid")
        return value


class InterpretRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=2000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)
    current_filters: FilterCriteria | None = None


def interpret_filters(
    job_id: str,
    payload: InterpretRequest,
    llm_configuration: dict[str, Any] | None = None,
    job_context: dict[str, Any] | None = None,
    ai_provider: Any | None = None,
) -> dict[str, Any]:
    """Use a configured LLM for interpretation; validate and otherwise parse safely."""
    if SENSITIVE_LINE.search(payload.message) or any(
        SENSITIVE_LINE.search(turn.content) for turn in payload.history
    ):
        unchanged = payload.current_filters or FilterCriteria(job_id=job_id)
        data = unchanged.model_dump()
        data["job_id"] = job_id
        data["clarification_questions"] = [
            "ResumeAI cannot filter on protected or sensitive personal characteristics. Restate the request using job-related skills or documented evidence."
        ]
        draft = FilterCriteria.model_validate(data)
        return {
            "filters": draft.model_dump(mode="json"),
            "prompt_version": PROMPT_VERSION,
            "provider": "policy_guard",
            "ready_to_apply": False,
        }
    if ai_provider is not None:
        output = _call_ai_provider(job_id, payload, ai_provider, job_context)
        draft = FilterCriteria.model_validate(output)
        if draft.job_id != job_id:
            raise ValueError("LLM returned a different job identifier")
        draft = _mark_unknown_terms(draft)
        draft = _add_manual_review_notes(draft)
        return {
            "filters": draft.model_dump(mode="json"),
            "prompt_version": PROMPT_VERSION,
            "provider": getattr(ai_provider, "provider_id", "configured_llm"),
            "ready_to_apply": not draft.clarification_questions,
        }
    if llm_configuration or (
        settings.llm_base_url and settings.llm_api_key and settings.llm_model
    ):
        try:
            output = (
                _call_ollama(job_id, payload, llm_configuration, job_context)
                if llm_configuration
                else _call_llm(job_id, payload)
            )
            draft = FilterCriteria.model_validate(output)
            if draft.job_id != job_id:
                raise ValueError("LLM returned a different job identifier")
            draft = _mark_unknown_terms(draft)
            draft = _add_manual_review_notes(draft)
            provider = "ollama_local" if llm_configuration else "configured_llm"
            return {
                "filters": draft.model_dump(mode="json"),
                "prompt_version": PROMPT_VERSION,
                "provider": provider,
                "ready_to_apply": not draft.clarification_questions,
            }
        except (
            ValueError,
            ValidationError,
            TimeoutError,
            urllib.error.URLError,
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
        ):
            # A deterministic, validated fallback is safer than applying malformed model output.
            draft = interpret_deterministically(job_id, payload)
            draft = _add_manual_review_notes(draft)
            draft.clarification_questions.append(
                "The language model was unavailable or returned invalid criteria. Review the deterministic draft before applying it."
            )
            return {
                "filters": draft.model_dump(mode="json"),
                "prompt_version": PROMPT_VERSION,
                "provider": "deterministic_fallback",
                "ready_to_apply": False,
            }
    draft = interpret_deterministically(job_id, payload)
    draft = _add_manual_review_notes(draft)
    return {
        "filters": draft.model_dump(mode="json"),
        "prompt_version": PROMPT_VERSION,
        "provider": "deterministic_fallback",
        "ready_to_apply": not draft.clarification_questions,
    }


def _add_manual_review_notes(draft: FilterCriteria) -> FilterCriteria:
    notes = []
    if draft.experience_conditions.minimum_years is not None:
        notes.append(
            "Years of experience are shown for manual review and will not filter or exclude candidates automatically."
        )
    if draft.education_conditions:
        notes.append(
            "Education conditions require source-resume review and will not filter or exclude candidates automatically."
        )
    if draft.certification_conditions:
        notes.append(
            "Certification conditions require source-resume review and will not filter or exclude candidates automatically."
        )
    if draft.project_conditions:
        notes.append(
            "Project relevance requires source-evidence review; project relevance will not be filtered automatically."
        )
    data = draft.model_dump()
    data["manual_review_notes"] = list(dict.fromkeys(notes))[:5]
    return FilterCriteria.model_validate(data)


def _call_llm(job_id: str, payload: InterpretRequest) -> dict[str, Any]:
    # Resume data is intentionally excluded; only recruiter-authored text/context leaves the server.
    body = {
        "model": settings.llm_model,
        "temperature": 0,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "resumeai_filter_draft_v1",
                "strict": True,
                "schema": _strict_json_schema(FilterCriteria.model_json_schema()),
            },
        },
        "messages": [
            {"role": "system", "content": MASTER_PROMPT},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "job_id": job_id,
                        "current_filters": payload.current_filters.model_dump(
                            mode="json"
                        )
                        if payload.current_filters
                        else None,
                        "history": [turn.model_dump() for turn in payload.history[-8:]],
                        "new_recruiter_request": payload.message,
                    },
                    ensure_ascii=False,
                ),
            },
        ],
    }
    url = settings.llm_base_url.rstrip("/") + "/chat/completions"
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {settings.llm_api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(
        request, timeout=settings.llm_request_timeout_seconds
    ) as response:
        payload_json = json.loads(response.read(1_000_000))
    content = payload_json["choices"][0]["message"]["content"]
    if not isinstance(content, str):
        raise ValueError("LLM content is not a JSON string")
    return json.loads(content)


def _call_ai_provider(
    job_id: str,
    payload: InterpretRequest,
    ai_provider: Any,
    job_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Use the unified AIProvider abstraction; resume content is never sent."""
    messages = [
        {"role": "system", "content": MASTER_PROMPT},
        {
            "role": "user",
            "content": json.dumps(
                {
                    "job_id": job_id,
                    "current_filters": payload.current_filters.model_dump(mode="json")
                    if payload.current_filters
                    else None,
                    "history": [turn.model_dump() for turn in payload.history[-8:]],
                    "new_recruiter_request": payload.message,
                    "approved_job_context": job_context,
                },
                ensure_ascii=False,
            ),
        },
    ]
    result = ai_provider.generate(
        messages,
        temperature=0.0,
        response_format={"type": "json_object"},
    )
    raw = result.content.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    return json.loads(raw)


def _call_ollama(
    job_id: str,
    payload: InterpretRequest,
    configuration: dict[str, Any],
    job_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Use a locally configured Ollama model; resume content is never included."""
    body = {
        "model": configuration["model"],
        "stream": False,
        "format": _strict_json_schema(FilterCriteria.model_json_schema()),
        "options": {
            "temperature": configuration.get("temperature", 0.0),
            "num_ctx": configuration.get("context_length", 4096),
            **({"num_gpu": 0} if configuration.get("execution_mode") == "cpu" else {}),
        },
        "keep_alive": f"{configuration.get('keep_alive_seconds', 300)}s",
        "messages": [
            {"role": "system", "content": MASTER_PROMPT},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "job_id": job_id,
                        "current_filters": payload.current_filters.model_dump(
                            mode="json"
                        )
                        if payload.current_filters
                        else None,
                        "history": [turn.model_dump() for turn in payload.history[-8:]],
                        "new_recruiter_request": payload.message,
                        "approved_job_context": job_context,
                    },
                    ensure_ascii=False,
                ),
            },
        ],
    }
    from app.llm.client import post_json
    from app.model_manager.resource_manager import scheduler

    try:
        with scheduler.request(
            configuration["model"], configuration.get("max_concurrent_requests", 1)
        ):
            response_json = post_json(
                configuration["base_url"],
                "/api/chat",
                body,
                configuration.get("timeout_seconds", 30),
            )
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc
    except ConnectionError as exc:
        raise urllib.error.URLError(str(exc)) from exc
    content = response_json["message"]["content"]
    if not isinstance(content, str):
        raise ValueError("Ollama content is not a JSON string")
    return json.loads(content)


def _mark_unknown_terms(draft: FilterCriteria) -> FilterCriteria:
    data = draft.model_dump()
    for field in ("required_skills", "preferred_skills", "excluded_skills"):
        accepted = []
        for value in data[field]:
            canonical = ALIASES.get(str(value).strip().casefold())
            if canonical:
                accepted.append(canonical)
            else:
                data["unresolved_terms"].append(str(value))
        data[field] = accepted
    if data["unresolved_terms"]:
        data["clarification_questions"].append(
            "Review unsupported or ambiguous skill terms: "
            + ", ".join(dict.fromkeys(data["unresolved_terms"]))
        )
    return FilterCriteria.model_validate(data)


def _strict_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Make the Pydantic schema conform to strict JSON-schema API requirements."""
    normalized = dict(schema)
    properties = normalized.get("properties")
    if isinstance(properties, dict):
        normalized["required"] = list(properties)
        normalized["additionalProperties"] = False
        normalized["properties"] = {
            key: _strict_json_schema(value) if isinstance(value, dict) else value
            for key, value in properties.items()
        }
    if isinstance(normalized.get("items"), dict):
        normalized["items"] = _strict_json_schema(normalized["items"])
    for definition_key in ("$defs", "definitions"):
        if isinstance(normalized.get(definition_key), dict):
            normalized[definition_key] = {
                key: _strict_json_schema(value)
                for key, value in normalized[definition_key].items()
            }
    for union_key in ("anyOf", "oneOf", "allOf"):
        if isinstance(normalized.get(union_key), list):
            normalized[union_key] = [
                _strict_json_schema(value) if isinstance(value, dict) else value
                for value in normalized[union_key]
            ]
    normalized.pop("default", None)
    return normalized


def interpret_deterministically(
    job_id: str, payload: InterpretRequest
) -> FilterCriteria:
    data = (
        payload.current_filters.model_dump()
        if payload.current_filters
        else FilterCriteria(job_id=job_id).model_dump()
    )
    data["job_id"] = job_id
    data["clarification_questions"] = []
    text = payload.message.casefold()
    if re.search(r"\b(i meant|instead|replace|remove|forget|correction)\b", text):
        data["unresolved_terms"] = []
    # Simple explicit negations and taxonomy mentions; aliases are never expanded semantically.
    for alias, canonical in ALIASES.items():
        if re.search(
            rf"\b(?:not|without|exclude|excluding|but no|don't include)\s+(?:mention\s+)?{re.escape(alias)}\b",
            text,
        ):
            if canonical not in data["excluded_skills"]:
                data["excluded_skills"].append(canonical)
            data["required_skills"] = [
                x for x in data["required_skills"] if x != canonical
            ]
            data["preferred_skills"] = [
                x for x in data["preferred_skills"] if x != canonical
            ]
            continue
        if re.search(rf"(?<![\w]){re.escape(alias)}(?![\w])", text):
            preferred = bool(
                re.search(
                    rf"\b(prefer|preferred|bonus|nice.to.have|optional)\b.{{0,45}}{re.escape(alias)}\b",
                    text,
                )
            )
            target = "preferred_skills" if preferred else "required_skills"
            if canonical not in data[target]:
                data[target].append(canonical)
    newly_unresolved = []
    for term in UNSUPPORTED_TERMS:
        if re.search(rf"(?<![\w]){re.escape(term)}(?![\w])", text):
            if term not in data["unresolved_terms"]:
                data["unresolved_terms"].append(term)
            newly_unresolved.append(term)
    if newly_unresolved:
        data["clarification_questions"].append(
            "These terms are not in the approved skill taxonomy: "
            + ", ".join(dict.fromkeys(newly_unresolved))
            + ". Clarify the exact skill or request a taxonomy review."
        )
    if any(
        phrase in text for phrase in ("internship", "internships", "intern experience")
    ):
        if re.search(r"\b(prefer|preferred|bonus|nice.to.have|optional)\b", text):
            data["experience_conditions"]["internship_preferred"] = True
            if len(data["sorting"]) < 4 and not any(
                item.get("field") == "internship_evidence" for item in data["sorting"]
            ):
                data["sorting"].insert(
                    0, {"field": "internship_evidence", "direction": "desc"}
                )
        else:
            data["experience_conditions"]["internship_required"] = True
            if "internships" not in data["evidence_conditions"]:
                data["evidence_conditions"].append("internships")
    for section, phrases in {
        "professional_experience": (
            "professional experience section",
            "work experience section",
            "employment history section",
        ),
        "projects": ("project section", "projects section"),
        "education": ("education section",),
        "certifications": ("certification section", "certifications section"),
    }.items():
        if (
            any(phrase in text for phrase in phrases)
            and section not in data["evidence_conditions"]
        ):
            data["evidence_conditions"].append(section)
    if "at least" in text and re.search(r"\byears?\b", text):
        number = re.search(r"at least\s+(\d+(?:\.\d+)?)\s+years?", text)
        if number:
            data["experience_conditions"]["minimum_years"] = float(number.group(1))
        else:
            data["clarification_questions"].append(
                "How many years of experience should be required?"
            )
    if any(
        term in text
        for term in ("project", "education", "degree", "certification", "certificate")
    ):
        phrase = payload.message.strip()
        if (
            any(term in text for term in ("project", "projects"))
            and "section" not in text
        ):
            data["project_conditions"] = [phrase[:300]]
        if (
            any(term in text for term in ("education", "degree"))
            and "education section" not in text
        ):
            data["education_conditions"] = [phrase[:300]]
        if (
            any(term in text for term in ("certification", "certificate"))
            and "certification section" not in text
            and "certifications section" not in text
        ):
            data["certification_conditions"] = [phrase[:300]]
    if "sort" in text or "order" in text:
        field = next(
            (key for key in SORT_FIELDS if key.replace("_", " ") in text), None
        )
        if field:
            direction = (
                "asc"
                if any(
                    term in text
                    for term in ("lowest first", "ascending", "least first")
                )
                else "desc"
            )
            data["sorting"] = [{"field": field, "direction": direction}]
        else:
            data["clarification_questions"].append(
                "Which supported matching dimension should sort the candidates?"
            )
    if re.search(r"\b(excellent|strong|lots of|significant) experience\b", text):
        data["clarification_questions"].append(
            "Please specify a measurable experience condition, or leave experience as evidence for manual review."
        )
    if not any(
        (
            data["required_skills"],
            data["preferred_skills"],
            data["excluded_skills"],
            data["experience_conditions"].get("internship_required"),
            data["experience_conditions"].get("internship_preferred"),
            data["sorting"],
            data["evidence_conditions"],
        )
    ):
        data["clarification_questions"].append(
            "Name one or more supported skills, an internship condition, or a matching dimension to sort by."
        )
    return FilterCriteria.model_validate(data)

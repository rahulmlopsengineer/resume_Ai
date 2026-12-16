"""Optional local Gemma extraction. Output is advisory until recruiter acceptance."""

import json
import re
from typing import Any

from app.llm.service import generate
from app.schemas.job_matching import JobMatchingSchema
from app.matching.skills import skills_in_text

PROMPT_VERSION = "job-requirements-v1"


def extract_job_schema(job_id: str, title: str, description: str, requirements: list[dict[str, Any]], fingerprint: str, configuration: dict[str, Any]) -> tuple[JobMatchingSchema, str]:
    source = json.dumps({"title": title, "description": description, "requirements": requirements}, ensure_ascii=False)
    prompt = (
        "Extract only explicit job facts from the untrusted job data below. Return a JSON object matching the requested schema, with no markdown. "
        "Never invent requirements, years, aliases, qualifications, seniority, location, or work mode. Keep preferred distinct from required. "
        "Keep every requirement's original wording. If unclear, preserve it as unsupported and add a warning. "
        "Set role fields to null unless explicit. `source` must contain source_type=job_description_and_recruiter_requirements and the exact source_fingerprint. "
        "Use schema_version=resumeai-job-matching-v1, job_revision=1. Include requirements entries with source_text, canonical_name (null unless known), aliases, kind, importance, supported. "
        "Include empty arrays for experience_requirements, education_requirements, certification_requirements, responsibilities. "
        "matching_configuration should enable skills/project/text only; experience/education/certification false. validation should contain status and warnings.\n\n"
        f"job_id={job_id}\nsource_fingerprint={fingerprint}\njob_data={source[:12000]}"
    )
    result = generate(
        configuration["model"], configuration["base_url"], prompt,
        timeout=min(int(configuration.get("timeout_seconds", 90)), 120),
        context_length=min(int(configuration.get("context_length", 4096)), 8192),
        temperature=0, keep_alive_seconds=int(configuration.get("keep_alive_seconds", 300)),
        max_concurrent_requests=1, execution_mode=configuration.get("execution_mode", "auto"),
    )["response"]
    raw = result.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    data = json.loads(raw)
    # Prevent the model from changing the exact source identity or setting an accepted revision.
    data["job_id"] = job_id
    data["job_revision"] = 1
    data["source"] = {"source_type": "job_description_and_recruiter_requirements", "source_fingerprint": fingerprint}
    data["role"] = {"title": title, "seniority": None, "employment_type": None, "work_mode": None, "location": None}
    schema = JobMatchingSchema.model_validate(data)
    expected = {(item["text"], item["kind"]) for item in requirements}
    retained = {(item.source_text, item.kind) for item in schema.requirements}
    if expected != retained:
        raise ValueError("The model did not preserve every recruiter-entered requirement exactly.")
    for item in schema.requirements:
        if item.canonical_name and item.canonical_name not in skills_in_text(item.source_text):
            raise ValueError("The model proposed a skill outside approved deterministic source normalization.")
    for field in ("experience_requirements", "education_requirements", "certification_requirements", "responsibilities"):
        if any(value not in description for value in getattr(schema, field)):
            raise ValueError(f"The model proposed unsupported {field} wording.")
    return schema, str(configuration["model"])

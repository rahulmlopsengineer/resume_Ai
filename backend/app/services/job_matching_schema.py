"""Build and persist reproducible job schema revisions; never infer unsupported facts."""

import hashlib
import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.matching.skills import SKILL_TAXONOMY, skills_in_text
from app.models.entities import Job, JobMatchingSchema
from app.schemas.job_matching import JobMatchingSchema as JobSchema

JOB_SCHEMA_VERSION = "resumeai-job-matching-v1"


def _source(job: Job) -> tuple[dict[str, Any], str]:
    requirements = sorted(job.requirements, key=lambda req: (req.kind.value, str(req.id)))
    content = {
        "title": job.title,
        "description": job.description,
        "requirements": [
            {"text": req.text, "kind": req.kind.value, "importance": req.importance}
            for req in requirements
        ],
    }
    encoded = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return content, hashlib.sha256(encoded.encode()).hexdigest()


def build_schema(job: Job, revision: int) -> JobSchema:
    content, fingerprint = _source(job)
    full_text = f"{job.title}\n{job.description}\n" + "\n".join(req["text"] for req in content["requirements"])
    parsed_requirements = []
    for req in content["requirements"]:
        canonicals = skills_in_text(req["text"])
        # Keep unknown recruiter wording as an unresolved requirement; do not drop it.
        if canonicals:
            for canonical in canonicals:
                parsed_requirements.append({
                    "source_text": req["text"], "canonical_name": canonical,
                    "aliases": [a for a in SKILL_TAXONOMY[canonical] if a.casefold() != canonical.casefold()],
                    "kind": req["kind"], "importance": req["importance"], "supported": True,
                })
        else:
            parsed_requirements.append({
                "source_text": req["text"], "canonical_name": None, "aliases": [],
                "kind": req["kind"], "importance": req["importance"], "supported": False,
            })
    years = []
    for match in re.finditer(r"\b(\d+(?:\.\d+)?)\s*\+?\s*years?\b", full_text, re.I):
        years.append(match.group(0))
    # Do not claim semantic extraction for free-text categories: retain explicit source lines only.
    descriptions = [line.strip() for line in job.description.splitlines() if line.strip()]
    education = [line for line in descriptions if re.search(r"\b(degree|diploma|bachelor|master|phd|education)\b", line, re.I)]
    certifications = [line for line in descriptions if re.search(r"\b(certification|certified|certificate)\b", line, re.I)]
    responsibilities = [line for line in descriptions if re.search(r"\b(responsible|responsibilities|build|develop|maintain|lead|manage|design)\b", line, re.I)]
    return JobSchema.model_validate({
        "schema_version": JOB_SCHEMA_VERSION, "job_id": str(job.id), "job_revision": revision,
        "source": {"source_type": "job_description_and_recruiter_requirements", "source_fingerprint": fingerprint},
        "role": {"title": job.title, "seniority": None, "employment_type": None, "work_mode": None, "location": None},
        "requirements": parsed_requirements, "experience_requirements": years,
        "education_requirements": education, "certification_requirements": certifications,
        "responsibilities": responsibilities,
        "matching_configuration": {"skill_matching_enabled": True, "experience_matching_enabled": False, "education_matching_enabled": False, "certification_matching_enabled": False, "project_evidence_enabled": True, "text_similarity_enabled": True},
        "validation": {"status": "validated", "warnings": ["Skill coverage means explicit mentions, not proficiency.", "Experience, education, certification and responsibility matches are not evaluated by the current matcher."]},
    })


def current_schema(session: Session, job: Job, *, create_if_missing: bool = True) -> tuple[JobMatchingSchema, JobMatchingSchema | None]:
    content, fingerprint = _source(job)
    del content
    latest = session.scalar(select(JobMatchingSchema).where(JobMatchingSchema.job_id == job.id).order_by(JobMatchingSchema.job_revision.desc()).limit(1))
    if latest and latest.source_fingerprint == fingerprint:
        return JobSchema.model_validate(latest.schema_json), latest
    if not create_if_missing:
        return build_schema(job, (latest.job_revision + 1) if latest else 1), None
    revision = latest.job_revision + 1 if latest else 1
    schema = build_schema(job, revision)
    row = JobMatchingSchema(job_id=job.id, job_revision=revision, schema_version=schema.schema_version, schema_json=schema.model_dump(mode="json"), source_fingerprint=fingerprint, model_provider="deterministic", model_name=None, validation_status="validated")
    session.add(row)
    session.flush()
    return schema, row


def save_schema(session: Session, job: Job, data: dict[str, Any], *, provider: str, model_name: str | None, prompt_version: str = "job-requirements-v1") -> JobMatchingSchema:
    latest = session.scalar(select(JobMatchingSchema).where(JobMatchingSchema.job_id == job.id).order_by(JobMatchingSchema.job_revision.desc()).limit(1))
    candidate = {**data, "job_id": str(job.id), "job_revision": (latest.job_revision + 1 if latest else 1)}
    candidate["matching_configuration"] = {
        "skill_matching_enabled": True,
        "experience_matching_enabled": False,
        "education_matching_enabled": False,
        "certification_matching_enabled": False,
        "project_evidence_enabled": True,
        "text_similarity_enabled": True,
    }
    raw_validation = candidate.get("validation")
    if not isinstance(raw_validation, dict):
        raise ValueError("Schema validation metadata must be an object.")
    existing_warnings = raw_validation.get("warnings", [])
    if not isinstance(existing_warnings, list) or any(not isinstance(item, str) for item in existing_warnings):
        raise ValueError("Schema validation warnings must be a list of text.")
    candidate["validation"] = {
        "status": "validated",
        "warnings": list(dict.fromkeys(existing_warnings + [
            "Skill coverage means explicit mentions, not proficiency.",
            "Experience, education, certification and responsibility matches are not evaluated by the current matcher.",
        ])),
    }
    validated = JobSchema.model_validate(candidate)
    _, fingerprint = _source(job)
    if validated.source.get("source_fingerprint") != fingerprint:
        raise ValueError("Schema source fingerprint does not match current job fields.")
    required_source = {(req.text, req.kind.value) for req in job.requirements}
    retained_source = {(req.source_text, req.kind) for req in validated.requirements}
    if not required_source.issubset(retained_source) or not retained_source.issubset(required_source):
        raise ValueError("Schema requirements must exactly retain the recruiter-entered wording and required/preferred status.")
    for item in validated.requirements:
        if item.canonical_name and item.canonical_name not in skills_in_text(item.source_text):
            raise ValueError("Canonical skills must be supported by the source requirement and approved deterministic taxonomy.")
    if validated.role.get("title") != job.title or any(validated.role.get(key) is not None for key in ("seniority", "employment_type", "work_mode", "location")):
        raise ValueError("Role title must match the job and unsupported role attributes must remain unspecified.")
    for field in ("experience_requirements", "education_requirements", "certification_requirements", "responsibilities"):
        if any(value not in job.description for value in getattr(validated, field)):
            raise ValueError(f"{field} must preserve exact source wording from the job description.")
    row = JobMatchingSchema(job_id=job.id, job_revision=validated.job_revision, schema_version=validated.schema_version, schema_json=validated.model_dump(mode="json"), source_fingerprint=fingerprint, model_provider=provider, model_name=model_name, prompt_version=prompt_version, validation_status="validated")
    session.add(row)
    session.flush()
    return row

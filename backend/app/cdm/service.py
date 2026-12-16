"""Build CDM snapshots from persisted extraction and job data."""

import hashlib
import json
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cdm.models import CDM_SCHEMA_VERSION, JobCDM, ResumeCDM
from app.models.entities import CDMSnapshot, Job, Resume, StructuredResume
from app.matching.skills import PRIVATE_DATA, SENSITIVE_LINE, skills_in_text


def _safe_section_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    safe = []
    for row in rows:
        text = str(row.get("text", ""))
        if SENSITIVE_LINE.search(text):
            continue
        safe.append({**row, "text": PRIVATE_DATA.sub("[redacted]", text)})
    return safe


def skill_mentions_from_cdm(payload: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Adapt CDM skill evidence to the existing matcher feature contract."""
    mentions: dict[str, list[dict[str, Any]]] = {}
    for skill in payload.get("skills", []):
        canonical = str(skill.get("canonical_name", ""))
        if not canonical:
            continue
        rows = []
        for evidence in skill.get("evidence", []):
            rows.append(
                {
                    "page_number": evidence.get("page_number"),
                    "start_offset": evidence.get("start_offset"),
                    "end_offset": evidence.get("end_offset"),
                    "matched_text": evidence.get("matched_text"),
                    "excerpt": evidence.get("source_text", ""),
                    "section": evidence.get("section") or "unclear",
                    "evidence_type": evidence.get("evidence_type") or "skill_mentioned",
                }
            )
        if rows:
            mentions[canonical] = rows
    return mentions


def _snapshot(
    session: Session, entity_type: str, entity_id: str, payload: dict[str, Any]
) -> dict[str, Any]:
    fingerprint = hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()
    latest = session.scalar(
        select(CDMSnapshot)
        .where(
            CDMSnapshot.entity_type == entity_type, CDMSnapshot.entity_id == entity_id
        )
        .order_by(CDMSnapshot.revision.desc())
        .limit(1)
    )
    if (
        latest
        and latest.source_fingerprint == fingerprint
        and latest.schema_version == CDM_SCHEMA_VERSION
    ):
        return {
            **latest.payload,
            "revision": latest.revision,
            "source_fingerprint": fingerprint,
        }
    revision = (latest.revision if latest else 0) + 1
    cdm_payload = {**payload, "revision": revision, "source_fingerprint": fingerprint}
    session.add(
        CDMSnapshot(
            entity_type=entity_type,
            entity_id=entity_id,
            revision=revision,
            schema_version=CDM_SCHEMA_VERSION,
            source_fingerprint=fingerprint,
            payload=cdm_payload,
        )
    )
    session.flush()
    return cdm_payload


def resume_cdm(session: Session, resume: Resume, candidate_id: UUID) -> dict[str, Any]:
    structured = session.scalar(
        select(StructuredResume).where(StructuredResume.resume_id == resume.id)
    )
    if (
        structured is None
        or resume.processing_status != "completed"
        or structured.processing_status != "completed"
    ):
        raise ValueError(
            "A successfully processed structured resume is required to build its CDM."
        )
    data = structured.structured_data or {}
    payload = {
        "cdm_schema_version": CDM_SCHEMA_VERSION,
        "entity_type": "candidate_resume",
        "candidate_id": str(candidate_id),
        "resume_id": str(resume.id),
        "source_document_id": str(resume.id),
        "full_name": None,
        "contact_information": None,
        "professional_summary": None,
        # Identity/contact fields are intentionally not inferred or copied into this exchange view.
        "personal_information": None,
        "skills": data.get("skills", []),
        "education": _safe_section_rows(data.get("education", [])),
        "work_experience": _safe_section_rows(data.get("work_experience", [])),
        "internships": _safe_section_rows(data.get("internships", [])),
        "projects": _safe_section_rows(data.get("projects", [])),
        "certifications": _safe_section_rows(data.get("certifications", [])),
        "achievements": [],
        "languages": _safe_section_rows(data.get("languages", [])),
        "extraction_metadata": data.get("extraction_metadata", {}),
        "evidence": _safe_section_rows(data.get("evidence", [])),
    }
    return ResumeCDM.model_validate(
        _snapshot(session, "candidate_resume", str(resume.id), payload)
    ).model_dump(mode="json")


def job_cdm(session: Session, job: Job) -> dict[str, Any]:
    requirement_rows = []
    required_skills = []
    preferred_skills = []
    experience_requirements = []
    education_requirements = []
    for item in job.requirements:
        sensitive = bool(SENSITIVE_LINE.search(item.text))
        terms = [] if sensitive else skills_in_text(item.text)
        requirement = {
            "requirement_id": str(item.id),
            "text": item.text,
            "kind": item.kind.value,
            "importance": item.importance,
            "supported_skills": terms,
            "support_status": "restricted"
            if sensitive
            else "supported"
            if terms
            else "not_evaluable",
        }
        requirement_rows.append(requirement)
        if not sensitive and terms:
            destination = (
                required_skills if item.kind.value == "required" else preferred_skills
            )
            destination.extend(
                {
                    "canonical_name": skill,
                    "requirement_id": str(item.id),
                    "importance": item.importance,
                }
                for skill in terms
            )
        lowered = item.text.casefold()
        if not sensitive and any(
            word in lowered for word in ("experience", "internship", "years", "year of")
        ):
            experience_requirements.append(requirement)
        if not sensitive and any(
            word in lowered for word in ("education", "degree", "diploma", "university")
        ):
            education_requirements.append(requirement)
    payload = {
        "cdm_schema_version": CDM_SCHEMA_VERSION,
        "schema_version": CDM_SCHEMA_VERSION,
        "entity_type": "job",
        "job_id": str(job.id),
        "job_title": job.title,
        "job_description": job.description,
        "required_skills": required_skills,
        "preferred_skills": preferred_skills,
        "experience_requirements": experience_requirements,
        "education_requirements": education_requirements,
        "job_category": None,
        "location": None,
        "requirements": requirement_rows,
    }
    return JobCDM.model_validate(
        _snapshot(session, "job", str(job.id), payload)
    ).model_dump(mode="json")


def snapshot_history(
    session: Session, entity_type: str, entity_id: str
) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(CDMSnapshot)
        .where(
            CDMSnapshot.entity_type == entity_type, CDMSnapshot.entity_id == entity_id
        )
        .order_by(CDMSnapshot.revision.desc())
    ).all()
    return [
        {
            "revision": row.revision,
            "schema_version": row.schema_version,
            "source_fingerprint": row.source_fingerprint,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]

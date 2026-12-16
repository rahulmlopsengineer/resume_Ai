# ResumeAI Common Data Model

ResumeAI exposes an authenticated, versioned exchange representation for jobs and successfully processed candidate resumes. The CDM is an adapter over the persisted `StructuredResume` and `Job` records; source extraction and matching continue to use their existing records.

## Contracts and endpoints

- `GET /api/v1/cdm/schema` returns the current schema contract (`resumeai-cdm-v1`).
- `GET /api/v1/jobs/{job_id}/cdm` returns a job snapshot and revision history.
- `GET /api/v1/jobs/{job_id}/candidates/{candidate_id}/cdm` returns the candidate's latest processed resume snapshot and revision history.

All endpoints require the recruiter bearer token. Job and candidate access is scoped to a job owned by that recruiter. Candidate CDM returns `409 CDM_NOT_READY` until successful structured processing exists. Missing jobs/candidates return 404.

## Versioning

Snapshots are stored in `cdm_snapshots`. The `source_fingerprint` is SHA-256 of canonical JSON over CDM source fields. Repeated reads with unchanged data return the same revision; changed source data creates a new immutable revision. Schema version is stored independently from parser and skill-taxonomy versions. Migration `20261210_cdm` adds the snapshot table without altering earlier records.

## Evidence and privacy

Skill evidence retains source excerpt, page, offsets, and section from structured extraction. The current matching pipeline adapts these canonical CDM skill records to the baseline evidence contract; TF-IDF still reads the original cleaned resume and job text. This is a detected mention, not a claim of proficiency. Section entries remain source text and are not transformed into inferred dates or credentials. Email/phone-like values are redacted from section evidence and lines matching the current sensitive-line filter are omitted. The CDM currently omits personal information rather than inferring or copying identifying values. Recruiter job requirements retain their original text and importance; unsupported or sensitive requirements are not upgraded to evidence by CDM conversion.

## Explorer

The authenticated `/cdm` dashboard page loads the schema, job snapshots, and candidate resume snapshots through these APIs. JSON output is intended for inspection and integration debugging. It does not make a hiring recommendation.

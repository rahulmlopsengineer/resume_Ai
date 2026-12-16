# CDM Schema

The public contract and version history are documented in [Common Data Model](common-data-model.md). Current schema: `resumeai-cdm-v1`.

Candidate endpoint (requires a recruiter bearer token and candidate visibility through an owned job):

```text
GET /api/v1/candidates/{candidate_id}/cdm
GET /api/v1/jobs/{job_id}/candidates/{candidate_id}/cdm
GET /api/v1/jobs/{job_id}/cdm
GET /api/v1/cdm/schema
```

The API returns validated Pydantic data. Revisions are persisted as immutable snapshots, and repeated reads of unchanged source data reuse the same revision. Skill evidence carries canonical skill, taxonomy version, source excerpt, page, offsets, and section. Explicit mentions are not evidence of proficiency.

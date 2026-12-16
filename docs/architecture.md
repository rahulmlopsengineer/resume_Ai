# Architecture

```mermaid
flowchart LR
  R[Recruiter browser] -->|HTTPS / bearer API token| F[Next.js dashboard]
  F -->|JSON and authorized file stream| A[FastAPI API]
  A --> D[(PostgreSQL in deployment / SQLite in development)]
  A --> S[(Private local volume or private S3 bucket)]
  W[SQL-backed worker] --> D
  W --> S
  A --> L[Structured stdout logs]
  W --> L
```

The existing architecture uses the database as its durable task queue. There is one API service and one separately run extraction worker; no Redis or Celery broker is required. The worker claims tasks in SQL, stores state and retry counts, and resets expired processing leases after `WORKER_TASK_TIMEOUT_SECONDS`. Matching remains synchronous and is appropriate only for the current small deployment size.

## Common Data Model and local models

The `app.cdm` adapter maps persisted structured resumes and recruiter-authored jobs into `resumeai-cdm-v1`. Immutable snapshots and fingerprints live separately in `cdm_snapshots`; this keeps upstream extraction and match-analysis records intact while consumers can inspect CDM revisions. The authenticated CDM Explorer calls the same APIs as external clients. Local model installation is delegated to the configured Ollama instance and uses its streamed layer progress; hardware telemetry is collected from the host OS and `nvidia-smi` when present. RAM/disk compatibility figures use catalog estimates, while the matching pipeline remains the existing TF-IDF and skill-coverage baseline.

The API checks configured bearer-token identity and job ownership before reading candidate records or streaming a resume. Resume objects have random internal keys; filenames are only download metadata. The storage adapter has local and S3-compatible implementations. API downloads are streamed through the authorization-checked backend, so the bucket is never public and no object URL is exposed to the dashboard.

The token identifies one configured recruiter. There are no user passwords, individual sessions, multi-tenant organizations, or enforced administrator/reviewer roles. Do not use this single-user authentication mode for a public multi-recruiter service.

# AI Resume Intelligence & Shortlisting Platform

The repository started without application code. Phase 1 established a FastAPI/SQLAlchemy backend. Phase 2 adds real PDF/DOCX ingestion, a database-backed task queue, a separate worker, private file storage, extraction persistence, status/retry/download APIs, and retention cleanup.

## Local setup (Windows PowerShell)

From the project directory:

```powershell
cd C:\Users\rahul\OneDrive\Desktop\resumeai
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
```

Edit `.env` and replace `INGESTION_API_TOKEN` with a long random value. Generate one with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

`INGESTION_USER_ID` is a configured single recruiter identity. The API creates that local user record when the token is first used. The default database is SQLite. Uploaded documents are stored in the user's local application-data directory (`%LOCALAPPDATA%\ResumeAI\private-resumes` on Windows), outside the OneDrive project folder, and are not served publicly. Set `RESUME_STORAGE_DIR` to a protected private volume if needed.

Model administration is optional. To enable installation, activation, testing and configuration controls, set `MODEL_ADMIN_API_TOKEN` to a separate long random secret in the backend `.env`. Keep it distinct from the recruiter token. The Model Management page keeps that administrator token in tab memory and sends it only to the backend. Install [Ollama](https://ollama.com/download) locally and keep OLLAMA_BASE_URL=http://127.0.0.1:11434 unless the backend is intentionally configured for another trusted Ollama host.

For the optional hosted recruiter-assistant provider, configure LLM_BASE_URL, LLM_MODEL, and LLM_API_KEY in the backend environment. The provider must implement the OpenAI-compatible /chat/completions endpoint and the structured JSON response format used by ResumeAI. In Docker Compose, these values are passed only to the API container (the worker receives an empty key). Keep the key in .env for local use and in a secret manager for hosting. This cloud key does not activate Gemma in Ollama or replace the local semantic-matching model. The assistant sends recruiter-authored chat/context only; it does not send candidate resume text.

Apply the initial schema migration:

```powershell
alembic upgrade head
```

Start the API in one PowerShell window:

```powershell
uvicorn app.main:app --reload --app-dir backend
```

Start the database queue worker in a second window:

```powershell
cd C:\Users\rahul\OneDrive\Desktop\resumeai
.\.venv\Scripts\Activate.ps1
python -m app.worker
```

The health check is `http://127.0.0.1:8000/api/v1/health`; interactive API documentation is at `http://127.0.0.1:8000/docs`.

## Candidate discovery assistant and OCR

The job workspace includes **Ask by role**, a conversational filter interpreter. Recruiter requests are converted into a reviewable draft; only after confirmation does ResumeAI run the existing versioned TF-IDF and skill-mention matcher. Unsupported skills and ambiguous requirements need clarification. Education, project relevance, and years of experience remain manual-review evidence. It does not produce a hiring probability or automatic hiring decision. The assistant and OCR configuration are described in [`docs/conversational-ai-and-ocr.md`](docs/conversational-ai-and-ocr.md).

The Model Management dashboard and its local API operations are documented in [`docs/model-management.md`](docs/model-management.md), including [Windows model installation](docs/model-installation.md), [hardware requirements](docs/hardware-requirements.md), and [resource optimization](docs/resource-optimization.md). The versioned Common Data Model API and dashboard explorer are documented in [`docs/common-data-model.md`](docs/common-data-model.md) and its [schema reference](docs/cdm-schema.md). Run `alembic upgrade head` after updating to create the model task, active feature, test history, and CDM snapshot tables.

Resume text stays on the ResumeAI server. If an LLM is configured, only recruiter-authored request/history text and filter context are sent to the configured OpenAI-compatible endpoint. The default interpreter is deterministic and local. OCR is also opt-in; the default PDF parser continues to use the existing local parser.

## Create a job and upload resumes

In PowerShell, set your token and create a job:

```powershell
$token = "the-token-from-.env"
$headers = @{ Authorization = "Bearer $token" }
$jobBody = @{
  title = "Data Engineer"
  description = "Build reliable data pipelines. Python and SQL experience preferred."
  created_by_id = "00000000-0000-0000-0000-000000000001"
  requirements = @()
} | ConvertTo-Json -Depth 5
$job = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/jobs -Headers $headers -ContentType "application/json" -Body $jobBody
$job.id
```

Upload one or more actual PDF/DOCX documents. Repeat `-F "files=@..."` for each file:

Generate the included synthetic PDF and DOCX samples first:

```powershell
python -m app.create_sample_resumes
```

```powershell
curl.exe -X POST "http://127.0.0.1:8000/api/v1/jobs/$($job.id)/resume-batches" `
  -H "Authorization: Bearer $token" `
  -F "files=@sample-data\synthetic-data-engineer.pdf" `
  -F "files=@sample-data\synthetic-data-engineer.docx"
```

The response includes the `batch_id` and each `task_id`/`resume_id`. Poll batch progress and file task states:

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/batches/<batch-id>" -Headers $headers
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/batches/<batch-id>/tasks" -Headers $headers
```

Completed extractions can be viewed at `/api/v1/resumes/<resume-id>/extraction`; authorized downloads use `/api/v1/resumes/<resume-id>/download`. Failed tasks can be retried with `POST /api/v1/tasks/<task-id>/retry`.

## Run the Phase 3 baseline matcher

After the worker reports the job's resume tasks as completed, trigger one versioned matching run:

```powershell
$run = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/jobs/$($job.id)/matching-analyses" -Headers $headers
$run | ConvertTo-Json -Depth 12
```

The response contains lexical TF-IDF/cosine similarity, weighted required/preferred skill mention coverage, matched/unresolved requirement records, and page/offset-linked evidence. The latest persisted run is available at `/api/v1/jobs/<job-id>/match-analyses`; authorized candidate-specific history is at `/api/v1/candidates/<candidate-id>/analysis`.

Signals remain separate: there is no composite score or hiring probability. Coverage records explicit mentions and is not a measure of skill mastery or qualification. Requirements outside the starter skill taxonomy are reported as not evaluable; protected-attribute requirements are excluded. Each analysis stores the algorithm, feature, scikit-learn and vectorizer versions, plus an input/corpus fingerprint. TF-IDF is fit over the job and all currently processed resumes in that job, so scores in one run share the same vocabulary and IDF values.

## Start the Phase 4 recruiter dashboard

Apply the latest forward migration after updating the project:

```powershell
cd C:\Users\rahul\OneDrive\Desktop\resumeai
.\.venv\Scripts\Activate.ps1
alembic upgrade head
```

Start the API and ingestion worker in separate terminals as described above. In a third terminal, start the Next.js dashboard:

```powershell
cd C:\Users\rahul\OneDrive\Desktop\resumeai\frontend
npm run dev
```

Open `http://localhost:3000`. Enter the same `INGESTION_API_TOKEN` configured in the project `.env` when prompted. The token stays in the active browser tab's memory and is cleared by refresh or sign out. The dashboard uses `http://127.0.0.1:8000/api/v1` by default; to change it, open Settings. An optional non-secret frontend build-time override can be set in `frontend/.env.local` as `NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000/api/v1`.

The dashboard includes persisted overview counts and audit activity, job creation/editing, PDF/DOCX batch upload with upload progress, batch task status and retries, versioned matching runs, candidate discovery filters and prioritized multi-criteria sorting, 2–5 candidate comparisons, browser-local saved filters, confirmed bulk review actions, recruiter notes/history, duplicate warnings, and full or selected CSV export. The configured backend bearer-token authentication and job ownership checks protect API data. CSV exports omit resume text and use formula-injection-safe cells. See [candidate discovery and review](docs/candidate-discovery.md) for the filters, review groups, limits, and API parameters.

The sign-in screen verifies the configured token against the authenticated API before opening the workspace. It is a single shared token rather than individual user accounts. The frontend layout, route/API mapping, accessibility conventions, and known missing endpoints are documented in [frontend architecture](docs/frontend-architecture.md).

Create an optimized frontend build with:

```powershell
cd C:\Users\rahul\OneDrive\Desktop\resumeai\frontend
npm run lint
npm test
npm run build
npm start
```

## Limits and current design

- Upload count, file size, page count, DOCX archive size, retry count, backoff, storage directory, and retention period are environment-configurable. Defaults are in `.env.example`.
- PDFs use `pypdf`; DOCX uses `python-docx`. PDF page numbers are retained. DOCX has no reliable page mapping here, so extracted content is returned as one document segment.
- Scanned/empty PDFs are flagged for OCR; OCR is not enabled and no external service receives resumes.
- Exact document hashes and a bounded normalized-text similarity check identify possible duplicate resumes within the same job. New uploads still create separate applications and are marked with `duplicate_of_resume_id`; a duplicate warning is not proof of the same person and never deletes a record.
- The worker is a durable SQL database poller, because Phase 1 selected no external broker. Run one worker with SQLite. PostgreSQL supports row-level claim locking for multiple workers.
- Resume deletion and the configurable retention sweep remove the private file and extraction content while retaining application and recruiter review history. Deleted records are marked so the task history remains visible.
- Organization/tenant models do not exist; authorization currently checks the configured recruiter token and job ownership. The static token is a local single-user setup and is not a production authentication system.
- The Phase 3 skill taxonomy is intentionally small and code-configured in `backend/app/matching/skills.py`. Evidence means a phrase appeared in resume text; section tags provide context, not a claim of proficiency. TF-IDF is a transparent lexical retrieval baseline, not candidate quality.
- A matching run currently executes synchronously in the API request. This is suitable for local/small batches; larger applicant sets should move matching runs onto the background queue before production use.
- This baseline has synthetic regression tests only. It has not been evaluated against independent human relevance judgments and must not be treated as a validated ranking or hiring decision tool.
- Phase 5 adds a synthetic-only offline evaluation harness. Its current relevance grades and skill labels are provisional author annotations, not independent human-reviewed ground truth; the measured scores are diagnostic only and do not establish real-world performance or fairness.
- OCR, malware scanning, multi-tenant access, and authenticated evaluation-report delivery remain future hardening work. The recruiter dashboard already supports PDF/DOCX upload and reports batch processing status. Failed parsing never creates a negative candidate decision.

## Tests

```powershell
python -m pytest backend/tests -q
```

Tests create synthetic PDF/DOCX documents and an in-memory database. They cover parsing, Unicode DOCX text, empty/corrupt input, signature/size checks, batch upload, duplicate detection, worker persistence, retry, owner authorization, safe downloads, deletion, retention, TF-IDF relevance comparisons, evidence locations, sensitive-field exclusion, matching API persistence, reproducible versioned runs, dashboard aggregates, candidate reviews, notes, audit history, and CSV export.

## Phase 5: offline evaluation and responsible use

Run the versioned synthetic benchmark from the repository root (activate the project virtual environment first):

```powershell
cd backend
python -m app.evaluation --output evaluation/reports/phase5-v1.json
```

The runner creates temporary PDF and DOCX versions of the entirely synthetic resumes, processes them with the production parser and cleaner, and passes parsed data to the production matching analysis. It writes a reproducible JSON report with the dataset seed, parser/algorithm/vectorizer versions, skill mention precision/recall/F1, evidence offset integrity, per-job TF-IDF and required-skill-coverage rankings with Recall@5, MRR, and NDCG@5, and PDF/DOCX consistency checks. No production database or real applicant data is used. Each signal is reported separately; the evaluation does not create a composite candidate score or hiring probability.

Dataset inputs and labels are separate in `backend/evaluation/datasets/v1/dataset.json`; review work is tracked in `annotation_template.csv`. Before treating relevance metrics as validation evidence, an independent reviewer should adjudicate relevance grades, expected skill mentions, and evidence spans using a documented rubric, record reviewer and adjudication status in a new dataset version, and rerun the same command. The checked-in labels are explicitly provisional. Synthetic data is useful for reproducibility and regression checks, but does not measure performance on real applicant populations or prove fairness. The benchmark checks consistency and evidence traceability; it does not establish hiring utility, skill proficiency, or job success.

## Phase 6: deployment and security readiness

The project now includes Docker Compose for a local PostgreSQL-backed demo, non-root API/frontend images, a separately health-checked worker, private local/S3-compatible resume storage, PostgreSQL connection settings, production environment validation, `/health` and `/ready`, request IDs/security headers, a per-process rate limit, and a GitHub Actions verification workflow. No real cloud deployment is configured or performed.

Read [architecture](docs/architecture.md), [deployment](docs/deployment.md), [security review](docs/security.md), [database](docs/database.md), [storage](docs/storage.md), [monitoring](docs/monitoring.md), [data retention](docs/data-retention.md), and [environment variables](docs/environment-variables.md). Production settings refuse short/default tokens, SQLite, an HTTP frontend origin, and incomplete S3 configuration. The existing shared bearer token is still only a single-user recruiter identity: individual login, sessions, role-based access, and tenant isolation are not implemented. Do not expose this as a public multi-recruiter service until that is addressed.

Run the local synthetic capacity smoke test with `cd backend; python -m app.evaluation.deployment_benchmark`. Its limits and one observed run are documented in [performance](docs/performance.md).

Run the local container demo from the repository root after copying `.env.example` to `.env`, setting a random `INGESTION_API_TOKEN` and PostgreSQL password, then:

```powershell
docker compose build
docker compose run --rm api alembic upgrade head
docker compose up -d
```

This binds frontend/API ports to localhost and is not a TLS-enabled hosted deployment. GitHub Actions verifies builds/tests and does not deploy. The repository directory currently has no Git metadata, so the workflow must be committed to a GitHub repository before it can run.

## Phase plan

1. Foundation: backend skeleton, schemas, database models, tests.
2. PDF/DOCX parsing and bulk ingestion. (Current phase.)
3. Transparent lexical matching baseline.
4. Recruiter dashboard, candidate review workflows, exports, and audit history. (Current phase.)
5. Synthetic offline evaluation, validation metrics, and responsible-use documentation.
6. Production-style packaging, storage options, operational checks, and security documentation; cloud deployment and multi-user authentication remain deployment-specific work.

## Optional local AI runtime (Phase 8)

ResumeAI can connect to a local Ollama service for recruiter assistance. The candidate matching baseline remains TF-IDF and evidence coverage. See [Ollama setup](docs/ollama-setup.md), [local runtime](docs/local-ai-runtime.md), [model installation](docs/model-installation.md), and [resource management](docs/resource-management.md). No language model is downloaded automatically.

After starting Ollama with `ollama serve`, use the authenticated Model Management page to review hardware status, install a catalog model only after explicit confirmation, test it, and optionally activate it. The local playground makes real inference calls; with no installed model or active Ollama service it reports that limitation. Run the API with one worker to keep model concurrency controls process-wide.

# ResumeAI Staging Deployment Report (Render + Neon + S3 + Vercel)

**Status Summary:** Local staging-readiness code changes, blueprint configuration, rollback runbook, SQLite Alembic migration regression check, backend/companion automated suites (with mocked S3/DB where noted), and Next.js production build checks are complete. **Live hosted staging checks on Neon, Render, S3, Vercel, and live Groq are `BLOCKED` or `NOT TESTED`** pending account provisioning, secrets, and user deployment actions. **The application is NOT production-ready until live hosted staging verification passes.**

---

## 1. Repository Audit Findings

- **Dependency & Packaging:** Backend dependencies are defined in root [pyproject.toml](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/pyproject.toml) (`fastapi==0.162.0`, `SQLAlchemy==2.0.40`, `alembic==1.15.2`, `psycopg[binary]==3.2.9`, `cryptography>=44.0.0`, optional `[cloud]` extra with `boto3==1.38.18`). There is no `requirements.txt`.
- **FastAPI Entry Point & Worker:**
  - Web API entry point: `uvicorn app.main:app --app-dir /app/backend --host 0.0.0.0 --port $PORT` inside [backend/Dockerfile](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/backend/Dockerfile) (`PYTHONPATH=/app/backend`).
  - Background worker entry point: `python -m app.worker` using the same Docker image and dependency set (`pip install '.[cloud]'`). No Redis/Celery broker is required; the worker polls SQL table `processing_tasks` via `SessionLocal` and `skip_locked=True`.
- **Health Endpoints:**
  - `GET /health` returns `{"status": "ok"}` and is configured as Render's `healthCheckPath` so transient S3 or Neon pauses do not trigger container restart loops.
  - `GET /ready` verifies database connectivity (`SELECT 1`) and `storage_healthcheck()` (`head_bucket` for S3, writable root check for local) and returns HTTP `503` when unavailable without leaking secrets, for post-deploy readiness checks.
- **Database & Alembic:**
  - [alembic.ini](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/alembic.ini) lives at the repository root (`script_location = backend/migrations`, `prepend_sys_path = backend`).
  - [env.py](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/backend/migrations/env.py) previously used only `DATABASE_URL`; updated to prefer `DIRECT_DATABASE_URL` over `DATABASE_URL` and normalize scheme URLs via `normalize_database_url()`.
  - Neon pooled hostnames (`-pooler.`) require `prepare_threshold=None` for `psycopg` 3 compatibility; handled via `database_connect_args()` in [base.py](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/backend/app/db/base.py).
- **Private Storage:** [storage.py](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/backend/app/ingestion/storage.py) supports both `local` and `boto3` `s3` with `ServerSideEncryption="AES256"` and streams authenticated owner downloads via `/api/v1/resumes/{id}/download` with `Cache-Control: no-store`.
- **Frontend API & Auth:**
  - [api.ts](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/frontend/src/lib/api.ts) uses `normalizeApiBase()` (appending `/api/v1` if omitted) and sends in-memory `Authorization: Bearer` tokens (`allow_credentials=False` in backend CORS).
  - [next.config.ts](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/frontend/next.config.ts) sets `output: process.env.VERCEL ? undefined : "standalone"`, supporting native Vercel builds.
- **Host Environment Findings:** Docker Desktop engine pipe was stopped and no local PostgreSQL 16 service was running; no Vercel/Render/S3 staging credentials or real `GROQ_API_KEY` were configured on this machine.

---

## 2. Files Changed

| File | Purpose |
| :--- | :--- |
| [config.py](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/backend/app/core/config.py) | Added `direct_database_url`, production PostgreSQL scheme validation (`postgres://`, `postgresql://`, `postgresql+psycopg://`), and `auth_signing_secret` strength enforcement in production multi-user/hybrid auth mode. |
| [base.py](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/backend/app/db/base.py) | Added `normalize_database_url()` and `database_connect_args()` setting `{"prepare_threshold": None}` for `-pooler.` Neon hostnames. |
| [env.py](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/backend/migrations/env.py) | Normalized migration URL with preference for `DIRECT_DATABASE_URL` / `settings.direct_database_url` and `NullPool`. |
| [main.py](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/backend/app/main.py) | Added FastAPI `lifespan` handler calling `engine.dispose()` on graceful shutdown. |
| [worker.py](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/backend/app/worker.py) | Added `SIGINT`/`SIGTERM` shutdown flag handling, `max_loops` support on `run_worker()`, and `engine.dispose()` cleanup in `finally`. |
| [Dockerfile](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/backend/Dockerfile) | Updated `CMD` to bind `0.0.0.0` on `${PORT:-8000}` via `uvicorn app.main:app --app-dir /app/backend` and added `COPY alembic.ini ./alembic.ini` so container pre-deploy migrations find Alembic config. |
| [.dockerignore](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/.dockerignore) | Added `*.db.*`, `*.sqlite`, `*.sqlite3`, `*.log`, and `**/.next-dev` exclusions so local DB backups and logs never enter the Docker build context. |
| [.env.example](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/.env.example) | Added `DIRECT_DATABASE_URL=`. |
| [render.yaml](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/render.yaml) | Added Render Blueprint defining `resumeai-staging-api` (`runtime: docker`, `dockerfilePath: backend/Dockerfile`, `dockerContext: .`, `preDeployCommand: alembic upgrade head`, `healthCheckPath: /health`) and `resumeai-staging-worker` (`dockerCommand: python -m app.worker`), sharing identical container dependencies and keeping all secrets external (`sync: false`). |
| [test_production_readiness.py](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/backend/tests/test_production_readiness.py) | Supplied valid `auth_signing_secret` in the `AI_CREDENTIALS_SECRET` settings test. |
| [test_staging_readiness.py](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/backend/tests/test_staging_readiness.py) | Added tests for Neon URL/pooler normalization, `AUTH_SIGNING_SECRET` validation, graceful `run_worker` loop exit, `/ready` S3 failure handling, and mocked S3 upload/worker/download/owner-delete/cross-user-denial/failure rollback. |
| [staging-rollback-runbook.md](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/docs/staging-rollback-runbook.md) | Created Render + Vercel + Neon PostgreSQL 16 + private S3 staging rollback runbook. |
| [staging-deployment-report.md](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/docs/staging-deployment-report.md) | This staging deployment report. |

---

## 3. Hosting Architecture

- **Frontend (Vercel Preview / Staging Branch):** Next.js App Router (`frontend/`), configured via `NEXT_PUBLIC_API_BASE_URL=https://<render-api-origin>/api/v1`. Never stores model weights or server secrets.
- **API Web Service (Render — `resumeai-staging-api`):** Docker image built from `backend/Dockerfile` (`dockerContext: .`), `dockerCommand: uvicorn app.main:app --app-dir /app/backend --host 0.0.0.0 --port $PORT`, `APP_ENV=production`, `DEPLOYMENT_MODE=cloud`, `AUTH_MODE=multi_user`, `preDeployCommand: alembic upgrade head`, `healthCheckPath: /health`.
- **Background Worker (Render — `resumeai-staging-worker`):** Same Docker image (`backend/Dockerfile`, `dockerContext: .`, `PYTHONPATH=/app/backend`), `dockerCommand: python -m app.worker`, sharing PostgreSQL and S3 configuration with the API service.
- **Database (Neon PostgreSQL 16):**
  - `DATABASE_URL`: Neon pooled connection URL (`-pooler.` hostname, `?sslmode=require`) for runtime API & worker traffic.
  - `DIRECT_DATABASE_URL`: Neon unpooled direct connection URL (`?sslmode=require`) for `alembic upgrade head`.
- **Object Storage (Private S3-Compatible Bucket):** Server-side AES256 encryption, `STORAGE_PROVIDER=s3`, private access only, streamed to authorized owners via backend API.
- **Local AI Runtime (User Windows Host):** Windows Local Companion (`local-companion/`) bound strictly to `127.0.0.1` + local Ollama runtime; cloud Render/Vercel deployments never bundle model weights or call `127.0.0.1`.

---

## 4. Actual Service Names and Deployment URLs

| Component | Planned Blueprint / Service Name | Live Staging URL / Status |
| :--- | :--- | :--- |
| Render API Web Service | `resumeai-staging-api` (in [render.yaml](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/render.yaml)) | **NOT PROVISIONED (`BLOCKED` — Render account login & deploy required)** |
| Render Background Worker | `resumeai-staging-worker` (in [render.yaml](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/render.yaml)) | **NOT PROVISIONED (`BLOCKED` — Render account login & deploy required)** |
| Neon PostgreSQL 16 | Staging project/branch (`neondb`) | **NOT PROVISIONED (`BLOCKED` — Neon connection URLs required)** |
| Private S3 Bucket | `STORAGE_BUCKET` | **NOT PROVISIONED (`BLOCKED` — S3 bucket & IAM credentials required)** |
| Vercel Frontend | Staging Preview / branch deployment (`frontend/`) | **NOT PROVISIONED (`BLOCKED` — Vercel login & `NEXT_PUBLIC_API_BASE_URL` required)** |

---

## 5. Neon Migration Results

| Check | Scope / Environment | Status | Evidence |
| :--- | :--- | :--- | :--- |
| SQLite Alembic empty-DB `upgrade head` regression | Local temporary SQLite DB | **PASS** | Upgraded empty DB from base through `20261217_multiuser_auth`; verified all 24 tables (`users`, `user_sessions`, `ai_provider_configs`, `model_install_tasks`, `model_feature_settings`, `model_test_runs`, `jobs`, `resumes`, `processing_tasks`, `match_analyses`, etc.). |
| Neon URL normalization & pooler `prepare_threshold=None` | Automated unit test | **PASS** | `test_neon_database_url_normalization_and_pooler_args` passed. |
| Empty Neon PostgreSQL 16 `alembic upgrade head` | Live Neon staging | **BLOCKED** | No Neon `DIRECT_DATABASE_URL` configured; local Docker daemon stopped and no local Postgres instance running. |

---

## 6. API Health Results

| Check | Scope / Environment | Status | Evidence |
| :--- | :--- | :--- | :--- |
| `GET /ready` `200` & `503` S3 failure handling | Automated FastAPI `TestClient` (SQLite + `_StubS3`) | **PASS** | `test_private_s3_upload_worker_download_delete_cross_user_and_failures` passed (`503` returned without secret leakage when `head_bucket` fails). |
| Production config rejection (SQLite / weak `AUTH_SIGNING_SECRET` / weak `AI_CREDENTIALS_SECRET`) | Automated unit tests | **PASS** | `test_staging_readiness.py` + `test_production_readiness.py` (`13 passed`). |
| Live Render `/health` and `/ready` | Live Render staging | **BLOCKED** | Pending Render service creation and deployment. |

---

## 7. Worker Results

| Check | Scope / Environment | Status | Evidence |
| :--- | :--- | :--- | :--- |
| Representative queued task (`QUEUED` -> `COMPLETED`) against `_StubS3` | Automated local test | **PASS** | `worker.process_one()` processed synthetic PDF uploaded to `_StubS3` to `TaskStatus.COMPLETED`. |
| Graceful shutdown `engine.dispose()` cleanup | Automated unit test | **PASS** | `test_worker_run_loops_exits_cleanly` passed. |
| Live Render Background Worker job execution | Live Render staging | **BLOCKED** | Pending Render worker deployment + Neon + S3. |

---

## 8. Vercel Build and Browser Verification

| Check | Scope / Environment | Status | Evidence |
| :--- | :--- | :--- | :--- |
| Frontend tests (`npm test`) | Local `frontend/` | **PASS** | `9` passed, `0` failed (`src/lib/api.test.mjs`). |
| TypeScript check (`npx tsc --noEmit`) | Local `frontend/` | **PASS** | Exit code `0`. |
| ESLint (`npm run lint`) | Local `frontend/` | **PASS** | Exit code `0`. |
| Next.js production build (`npm run build`) | Local `frontend/` | **PASS** | Built `26/26` routes including `/settings/ai-models`, `/ai-recruiter`, `/jobs`, `/candidates` (`Next.js 16.4.5`). |
| Deployed Vercel HTTPS Preview end-to-end browser verification | Live Vercel staging | **BLOCKED** | Pending Vercel login, staging deployment, and `NEXT_PUBLIC_API_BASE_URL` configuration. |

---

## 9. Authentication and Isolation Results

| Check | Scope / Environment | Status | Evidence |
| :--- | :--- | :--- | :--- |
| Registration, login, logout, logout-all, cross-user resume/job/provider isolation, role protection | Automated backend suite (`backend/tests`) | **PASS** | Full backend suite (`96 passed`, SQLite + FastAPI `TestClient`) covers auth lifecycle, cross-user 404/denial, provider config isolation, and model-admin RBAC. |
| Cross-user resume download & deletion denial on S3 storage path | Automated backend test (`_StubS3`) | **PASS** | Bob received `404` on Alice's synthetic resume `/download` and `DELETE`. |
| Hosted Vercel <-> Render auth lifecycle verification | Live hosted staging | **BLOCKED** | Pending Render + Neon + Vercel deployment. |

---

## 10. Storage Verification

| Check | Scope / Environment | Status | Evidence |
| :--- | :--- | :--- | :--- |
| Private S3 AES256 upload, owner stream download (`Cache-Control: no-store`), owner deletion, missing object `404`, S3 put-failure rollback | Automated test (`_StubS3` mock) | **PASS** | `test_private_s3_upload_worker_download_delete_cross_user_and_failures` passed (verified DB has no orphan `Resume`/`ProcessingTask` rows after `ConnectionError` on S3 upload). |
| Live S3-compatible bucket read/write/delete & CORS/IAM verification | Live staging S3 bucket | **BLOCKED** | Pending real `STORAGE_BUCKET` and S3 credentials. |

---

## 11. Groq Verification

| Check | Scope / Environment | Status | Evidence |
| :--- | :--- | :--- | :--- |
| AES-256-GCM credential encryption, masked API responses, rate-limit/timeout/invalid-key handling, per-user isolation | Automated mocked tests (`backend/tests`) | **PASS** | Included in `96 passed` backend test suite (mocked HTTP transport, no real `GROQ_API_KEY`). |
| Live Groq connectivity, model listing, normal & streaming inference on staging | Live hosted/local with user key | **NOT TESTED** | No real `GROQ_API_KEY` provided (user should configure only via Settings -> AI Models UI after deployment). |

---

## 12. Local Companion Verification

| Check | Scope / Environment | Status | Evidence |
| :--- | :--- | :--- | :--- |
| Companion automated tests (`local-companion/tests/test_companion.py`) | Automated local tests | **PASS** | `5 passed` (localhost binding, origin checks, token auth, catalog validation, SSE progress/cancel mocks). |
| Frontend companion normalization & SSE parser tests | Automated frontend tests | **PASS** | `src/lib/api.test.mjs` (`normalizeCompanionUrl`, pairing + SSE parser passed). |
| Chrome/Edge HTTPS Vercel-origin pairing, Private Network Access, token revocation & origin rejection | Live deployed HTTPS origin | **BLOCKED** | Requires deployed HTTPS Vercel staging origin configured in Local Companion origin allowlist. (Safari Private Network Access to `http://127.0.0.1` from HTTPS origins remains unsupported/blocked by browser policy unless tested manually.) |

---

## 13. Security Review

- **Local/Automated Verified (`PASS`):**
  - Production mode rejects SQLite URLs, missing/placeholder `AI_CREDENTIALS_SECRET`, and missing/weak `AUTH_SIGNING_SECRET`.
  - CORS uses `allow_credentials=False` with explicit origin allowlist (`ALLOWED_FRONTEND_ORIGINS` / `FRONTEND_URL`).
  - API responses include `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`, and `Strict-Transport-Security` in `app_env=production`.
  - Provider secrets use AES-256-GCM (`backend/app/ai/security.py`), never returned unmasked to frontend JS or `NEXT_PUBLIC_*`.
  - TF-IDF + canonical skill evidence matching remains independent of LLM inference (`backend/tests` matching regression suite passes).
  - No model weights or `.env` files are included in `render.yaml` or `backend/Dockerfile` runtime builds.
- **Pending Live Staging Checks (`BLOCKED` / `NOT TESTED`):**
  - Live HTTPS Vercel -> Render CORS/auth smoke test (`BLOCKED`).
  - Live S3 bucket public-access block confirmation (`BLOCKED`).
  - Live Groq prompt payload inspection confirming no uploaded resume payloads leak unintentionally (`NOT TESTED`).

---

## 14. Rollback Procedure

Detailed step-by-step staging rollback instructions are documented in [staging-rollback-runbook.md](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/docs/staging-rollback-runbook.md), covering:
- Recording pre-release Git SHA, Render deploy IDs (`resumeai-staging-api` & `resumeai-staging-worker`), Vercel Preview URL, and Neon UTC restore point before every release.
- Coordinated Render API + Worker deploy rollback + Vercel Preview revert/rollback.
- Neon point-in-time branch restore / forward-repair policy (never assuming code rollback rolls back PostgreSQL).
- Private S3 object preservation & versioning recovery rules.

---

## 15. Known Limitations

1. **Safari HTTPS -> `http://127.0.0.1` Local Companion:** Chrome and Edge support Private Network Access prompts for localhost HTTP companions from HTTPS origins; Safari behavior is untested and typically blocks mixed-content requests from HTTPS to `http://127.0.0.1`.
2. **No Signed S3 Redirects:** Resume downloads stream through the FastAPI backend (`/api/v1/resumes/{id}/download`) rather than generating short-lived S3 presigned URLs, which couples large-file download bandwidth to the Render API instance.
3. **In-Memory Rate Limiter Scope:** The middleware rate limiter in [main.py](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/backend/app/main.py) is per-process memory rather than shared across multi-instance Render replicas (adequate for single-instance staging).
4. **Pre-existing CI Format Check:** `ruff format --check` reports formatting differences in pre-existing [runner.py](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/backend/app/evaluation/runner.py) (left untouched outside staging scope).

---

## 16. Remaining Blockers

1. **Neon PostgreSQL 16 Staging Project (`BLOCKED`):** User needs to create a Neon staging branch/project and supply `DATABASE_URL` (pooled, `-pooler.`) and `DIRECT_DATABASE_URL` (direct) with `?sslmode=require`.
2. **Private S3-Compatible Bucket (`BLOCKED`):** User needs to provision a private bucket with versioning enabled and supply `STORAGE_BUCKET`, `STORAGE_REGION`, optional `STORAGE_ENDPOINT_URL`, `STORAGE_ACCESS_KEY`, and `STORAGE_SECRET_KEY`.
3. **Render Account & Blueprint Deploy (`BLOCKED`):** User needs to deploy [render.yaml](file:///C:/Users/rahul/OneDrive/Desktop/resumeai/render.yaml) on Render, enter secrets (`sync: false`), and share the staging API URL.
4. **Vercel Staging Preview Deploy (`BLOCKED`):** User needs to deploy `frontend/` to a staging/Preview branch with `NEXT_PUBLIC_API_BASE_URL=https://<render-api-host>/api/v1` and set `FRONTEND_URL` + `ALLOWED_FRONTEND_ORIGINS` on Render to that exact Vercel origin.
5. **Live Groq & HTTPS Companion Pairing (`NOT TESTED` / `BLOCKED`):** Pending Vercel staging URL and optional user-entered `GROQ_API_KEY` via `/settings/ai-models`.

---

## 17. Exact Test Commands and Results

All automated checks below were executed after the final repository edits:

| Command | Result | Status |
| :--- | :--- | :--- |
| `.\.venv\Scripts\python.exe -m pytest backend\tests -q` | `96 passed in 21.43s` (mocked S3/LLM transports; SQLite DBs) | **PASS** |
| `.\.venv\Scripts\python.exe -m pytest local-companion\tests\test_companion.py -q` | `5 passed in 1.92s` | **PASS** |
| `.\.venv\Scripts\ruff.exe check backend local-companion` | `All checks passed!` | **PASS** |
| `.\.venv\Scripts\ruff.exe format --check backend\app\evaluation backend\tests\test_production_readiness.py` | `5 files already formatted`, `Would reformat: backend\app\evaluation\runner.py` (pre-existing untouched file) | **FAIL** (pre-existing `runner.py`) |
| Clean temp SQLite `.\.venv\Scripts\alembic.exe -c alembic.ini upgrade head` | Upgraded empty DB to `20261217_multiuser_auth`; verified all 24 tables | **PASS** |
| `npm test` (in `frontend/`) | `9` passed, `0` failed (`src/lib/api.test.mjs`) | **PASS** |
| `npx tsc --noEmit` (in `frontend/`) | Exit code `0` | **PASS** |
| `npm run lint` (in `frontend/`) | Exit code `0` | **PASS** |
| `npm run build` (in `frontend/`) | Exit code `0`; built `26/26` Next.js 16.4.5 routes | **PASS** |
| Hosted Neon / Render / S3 / Vercel / Live Groq / Chrome & Edge HTTPS Companion | Not executed (no cloud accounts, DB URLs, S3 creds, or Groq key available) | **BLOCKED / NOT TESTED** |

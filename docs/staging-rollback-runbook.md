# ResumeAI Staging Rollback Runbook

This runbook covers safe rollback procedures for the ResumeAI **staging** environment across **Render** (API Web Service + Background Worker), **Vercel** (Next.js frontend), **Neon PostgreSQL 16**, and **private S3-compatible object storage**.

> Never run destructive database resets or `alembic downgrade` commands automatically on staging without first verifying schema compatibility and capturing a Neon restore point.

---

## 1. Pre-Release Checkpoints (Capture Before Every Staging Release)

Before pushing or promoting a staging release, record:

1. **Git / Staging Branch & Commit SHA**:
   - Branch: e.g., `staging`
   - Last known-good commit SHA: `<RECORD_BEFORE_DEPLOY>`
   - Target release commit SHA: `<RECORD_BEFORE_DEPLOY>`
2. **Render Known-Good Deployments**:
   - `resumeai-staging-api` deploy ID: `<RECORD_FROM_RENDER_DASHBOARD>`
   - `resumeai-staging-worker` deploy ID: `<RECORD_FROM_RENDER_DASHBOARD>`
3. **Vercel Known-Good Preview Deployment**:
   - Preview / Staging deployment URL & ID: `<RECORD_FROM_VERCEL_DASHBOARD>`
4. **Neon Pre-Migration Restore Point**:
   - Record exact UTC timestamp (and Neon branch/snapshot ID if on a plan supporting instant branches) **before** `alembic upgrade head` runs.
   - Verify current Alembic revision via direct connection:
     ```powershell
     $env:DIRECT_DATABASE_URL = "<NEON_DIRECT_URL>"
     alembic -c alembic.ini current
     ```

---

## 2. Application Rollback (Render + Vercel)

Use this procedure when a release introduces API regressions, worker errors, or frontend issues, **and** the database schema remains compatible with the previous application release.

### A. Roll Back Render Services (`resumeai-staging-api` and `resumeai-staging-worker`)

1. Open **Render Dashboard** -> **resumeai-staging-api** -> **Events / Deploys**.
2. Locate the last known-good deploy (`<LAST_GOOD_API_DEPLOY_ID>` at `<LAST_GOOD_COMMIT_SHA>`).
3. Click **Rollback to this deploy** (note: both API and Worker share the same repository SHA and `render.yaml` configuration).
4. Open **Render Dashboard** -> **resumeai-staging-worker** -> **Events / Deploys** and roll back to `<LAST_GOOD_WORKER_DEPLOY_ID>` from the **exact same commit SHA** so API and worker SQLAlchemy models and task schemas stay matched.
5. Verify API recovery:
   - `GET https://<RENDER_STAGING_URL>/health` -> `200 {"status": "ok"}`
   - `GET https://<RENDER_STAGING_URL>/ready` -> `200` with `database: "ready"` and `storage: "ready"`
6. Verify worker startup in Render logs:
   - Confirm `Resume worker started` appears without migration or schema errors, and no background task is stuck in `PROCESSING`.

### B. Roll Back Vercel Staging Frontend

1. Open **Vercel Dashboard** -> **Project** -> **Deployments**.
2. Filter to the **Preview / Staging** branch (never touch Production unless Production was affected).
3. Find `<LAST_GOOD_VERCEL_DEPLOY_URL>` matching `<LAST_GOOD_COMMIT_SHA>` (or re-deploy the reverted `staging` branch commit).
4. If rolling back via Git revert on the `staging` branch:
   ```bash
   git revert --no-edit <BAD_COMMIT_SHA>
   git push origin staging
   ```
   Wait for Vercel Preview and Render Blueprint auto-deploys to converge on the reverted SHA.
5. Verify frontend-to-API compatibility:
   - Open the staging Vercel URL in Chrome/Edge.
   - Verify registration/login, synthetic job creation, resume upload/matching, AI Recruiter Demo Mode, and `/settings/ai-models`.
   - Confirm `NEXT_PUBLIC_API_BASE_URL` points to the staging Render API origin (and backend `ALLOWED_FRONTEND_ORIGINS` matches the exact Vercel origin if an alias URL changed).

---

## 3. Database Rollback (Neon PostgreSQL 16)

> **Critical rule:** Rolling back Render or Vercel code does **not** roll back PostgreSQL schema or data changes.

### Migration Policy

- Prefer **expand-and-contract** backward-compatible migrations (add nullable columns or new tables first; defer column drops or renames to a later release after code is verified).
- **Never** automatically run `alembic downgrade` for migrations that transform, backfill destructively, or drop data/columns.
- Record any non-reversible migration below so operators use **forward repair** or **Neon point-in-time restore** instead of `alembic downgrade`:
  - `20261217_multiuser_auth` (and future column-removal migrations): treat as forward-repair or Neon snapshot restore targets rather than automatic downgrade.

### Option A — Backward-Compatible Schema (No DB Rollback Needed)

If the failed release only added nullable columns or additive tables (`CREATE TABLE`, `ADD COLUMN ... NULL`), keep the Neon database at the newer Alembic head and roll back Render + Vercel code only. Verify `/ready` and worker queries pass.

### Option B — Breaking Schema / Data Regression (Neon Point-in-Time Restore or Branch Recovery)

1. **Pause traffic / scale workers down first**:
   - Suspend `resumeai-staging-worker` in Render so queued jobs do not mutate rows mid-restore.
2. **Restore Neon to the pre-release timestamp / branch**:
   - In **Neon Console** -> **Branches** -> create a recovery branch restored to `<PRE_RELEASE_UTC_TIMESTAMP>` (point-in-time restore within plan retention), **or** reset the staging branch to that restore point.
3. **Update connection strings if switching to a recovery branch**:
   - Update `DATABASE_URL` (pooled Neon URL) and `DIRECT_DATABASE_URL` (direct Neon URL) in Render staging environment variables for both `resumeai-staging-api` and `resumeai-staging-worker`.
4. **Roll back Render API & Worker** to `<LAST_GOOD_COMMIT_SHA>`.
5. **Verify Alembic & Schema Alignment**:
   ```powershell
   $env:DIRECT_DATABASE_URL = "<RESTORED_NEON_DIRECT_URL>"
   alembic -c alembic.ini current
   ```
   Confirm `current` matches the revision expected by `<LAST_GOOD_COMMIT_SHA>`.
6. **Resume `resumeai-staging-worker`** and re-run API `/ready`, auth, and synthetic resume checks.

### Option C — Forward Repair Migration

When staging data written after deployment must be preserved:

1. Write a new additive Alembic migration fixing the schema/constraint bug without dropping user rows.
2. Test it against a Neon branch cloned from staging first (`alembic -c alembic.ini upgrade head`).
3. Deploy the patched commit to Render so `preDeployCommand` applies the forward migration once before worker/API traffic starts.

---

## 4. Storage Rollback & Object Consistency (Private S3)

> **Critical rule:** Do **not** delete objects from the private S3 staging bucket during a code rollback. Existing `Resume.storage_key` rows in PostgreSQL depend on those object keys.

### Rules During Code or DB Rollback

1. **Preserve S3 keys & ownership**:
   - Object keys (`resumes/<uuid>_<safe_filename>`) and `owner_user_id` ownership checks in PostgreSQL remain immutable across code rollbacks.
   - Never run bucket-wide deletes or prefix sweeps during incident recovery.
2. **Recovering Accidentally Deleted Staging Objects**:
   - Enable **S3 Bucket Versioning** on the staging bucket before staging launch.
   - If a staging object is deleted prematurely, restore the latest non-delete-marker version in S3 Console / AWS CLI using the `storage_key` recorded before deletion.
3. **Verify DB-to-S3 Consistency After a Database Point-in-Time Restore**:
   - Synthetic resumes uploaded *after* the Neon restore timestamp will exist in S3 as harmless orphans, while resumes created *before* the restore point must still exist in S3.
   - For active staging `Resume` rows (`processing_status != 'PURGED'`), verify `GET /api/v1/resumes/{id}/download` succeeds for the owner (and returns `404` for a different user).
   - Any missing object cleanly returns `404 RESUME_FILE_NOT_FOUND` rather than crashing the API.

---

## 5. Post-Rollback Verification Checklist

After any rollback, verify and record `PASS` / `FAIL`:

- [ ] `GET /health` returns `200 {"status": "ok"}`.
- [ ] `GET /ready` returns `200` with `database: "ready"` and `storage: "ready"`.
- [ ] Alembic `current` revision matches the rolled-back Render code SHA.
- [ ] Registration, login, logout, and cross-user isolation checks pass on synthetic accounts.
- [ ] Representative background worker task completes (`QUEUED` -> `COMPLETED`).
- [ ] Owner download (`Cache-Control: no-store`) and owner deletion succeed on a synthetic resume.
- [ ] Demo Mode works in AI Recruiter without Groq or Local Companion.
- [ ] Staging Vercel origin matches `ALLOWED_FRONTEND_ORIGINS` and loads without console CORS errors.

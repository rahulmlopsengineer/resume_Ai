# Phase 9 integration audit and plan

## Verification after Phase 9 changes

- Backend: 76 tests pass, including worker failure classification, safe diagnostic logging, explicit category recovery, source-file availability checks, audit entries, and processing idempotency.
- Ruff: passes.
- Frontend API tests: 6 pass.
- TypeScript: `npx tsc --noEmit` passes.
- ESLint: passes.
- Production build was not run to avoid interfering with a potentially active Next.js dev server.
- The project directory has no Git metadata, so changes cannot be reported with `git diff` or `git status`.

## Architecture audit

Resume upload and folder selection call the authenticated FastAPI ingestion API. The API validates PDF/DOCX uploads, stores files using random private object keys, and creates a resume, application, batch, and processing task. The database-backed worker parses documents, cleans text, normalizes sections into the resume CDM, persists extraction and structured resume rows, and marks tasks complete or failed. Matching reads persisted extractions/CDM data and a versioned job matching schema, stores versioned evidence results, and exposes them through authenticated candidate APIs. Recruiter review and chat actions are served through the same API and SQLAlchemy service layer.

Existing connected areas include: PDF/DOCX ingestion; OCR provider management; CDM persistence and snapshots; local Ollama/Gemma schema drafts; deterministic schema fallback; TF-IDF and skill-evidence matching; candidate and batch views; candidate comparison; manual review; CSV export; evaluation tooling; model/resource endpoints; retention/deletion; and audit events.

Known limitations and gaps found during inspection:

- Authentication is one configured recruiter token; this is not a multi-user identity or role system.
- Job schema extraction is a reviewed draft. Unsupported seniority, employment details, location, and work mode remain unknown; conversational clarification is not currently a persisted workflow.
- Matching measures supported skill mentions and TF-IDF similarity. Experience, education, and certification are preserved as source evidence but remain unevaluable by the current matcher.
- OCR and local language models are optional and require explicit configuration/installation; no model is downloaded automatically.
- Matching runs are resumable across 20-resume chunks; failed document processing remains independent from matching and needs explicit task recovery.

## Document-processing failure investigation

For the active job with 473 task records, the database contains 237 completed and 236 failed tasks. All 473 are PDFs. Failed tasks split evenly: 118 stopped at attempt 1 and 118 exhausted 3 attempts. Their stored error fields are all the generic `PROCESSING_ERROR` / `Document processing failed.` message.

The supplied worker log for task IDs in the 09:27 batch confirms the failure stage was `normalize_resume`, with `KeyError` at `structurer.py:64`. The cause was an internal section-name mismatch: experience headings produced `professional_experience`, while the normalizer's storage dictionary uses `work_experience`. The mapping was corrected and covered by tests. Subsequent same-sized uploads in the database completed successfully. The persisted task rows for the earlier 09:06 group have no traceback, so their individual exception cannot be independently verified from the database; their timing and generic category are consistent with the same pre-fix worker failure.

The later successful uploads were separate resume/task records, not recovery of the failed IDs. Duplicate markers exist on 118 failed records and 118 completed records. Do not delete or merge those records automatically. A read-only storage probe in this environment did not find the configured private storage directory, so task recovery must verify that each original object is present in the actual running application before requeueing it; if absent, the recruiter must re-upload that document.

## Phase 9 changes implemented

- Worker failures now get categorized as permanent versus retryable, with stage, attempt, safe error text, and traceback locations logged without resume contents or filenames.
- Authenticated `POST /api/v1/batches/{batch_id}/retry-failed` requeues explicitly selected task IDs or a failure category (up to 100 per request). It verifies every original object before changing any task, resets retry state, and records audit events. No automatic bulk retry was added.
- The batch detail page has selected-task and category retry controls, confirmation prompts, and status notices.
- Synthetic regression tests cover the post-fix upload/worker path, recovery and idempotency, missing source file handling, and KeyError classification.
- The implementation does not automatically restore or reprocess the user's historical failures. Recovery results depend on the originals being present in the backend's configured private storage.

## Recovery report (before new recovery UI)

- Historical task rows: 236 failed, 237 completed.
- Historical failed rows safely requeued by this implementation: 0.
- Current recovery result: not attempted; source-object presence must be checked by the running API before requeue.
- Failure details available in persisted fields: generic only; the supplied logs provide the confirmed `normalize_resume` cause for the indicated subset.

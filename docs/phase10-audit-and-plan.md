# Phase 10 architecture audit and implementation plan

## Audit

### Implemented and reusable

- FastAPI ingestion and database-backed worker support PDF/DOCX extraction, optional LiteParse OCR, private object storage, and CDM persistence with page evidence.
- Job Matching Schemas and Resume CDM snapshots are versioned and validated.
- The matcher persists immutable run records. TF-IDF cosine similarity, required/preferred explicit skill-mention coverage, requirement outcomes, evidence page/offsets, input fingerprints, schema/CDM revisions, and vectorizer metadata are kept separate.
- A deterministic skill taxonomy already supports approved aliases such as JS/JavaScript, TS/TypeScript, Postgres/PostgreSQL, and React.js/React. Skill mentions are not treated as proficiency.
- Candidate evidence/profile pages, 2–5 candidate comparison, recruiter chat, model management, hardware probes, audit history, and synthetic evaluation are present.
- Existing single-token recruiter authentication and job-ownership checks must continue to guard all new APIs.

### Partial or missing

- There is no provider-independent embedding interface or semantic matching execution. `docs/embedding-models.md` explicitly says semantic matching is not integrated and no embedding model is installed by this phase.
- Matching persistence uses JSON fields and can retain additive method metadata without a database migration, but there is no dedicated embedding model, threshold, method, or stale-analysis API/UI.
- The frontend has job-level matching actions and evidence views, but no dedicated `/matching`, `/comparison`, `/analytics/skills`, or `/matching/history` pages. Existing comparison is embedded within a job's candidate table.
- Recruiter chat handles a limited set of deterministic workflows. It has no registered candidate-evidence/search/comparison/skill-distribution tools.
- Synthetic evaluation covers the baseline; it does not benchmark a semantic method or its false-match rate.
- Model catalog and health facilities exist, but the embedding model role is not activated for semantic matching.

### Technical decisions

- Keep TF-IDF as the stable baseline and persist its values independently.
- Add exact, reviewed aliases only for concepts that are genuine synonyms. Similar but distinct concepts (for example, PyTorch vs. deep learning) will not become canonical aliases.
- Make Ollama embeddings an optional adapter using its local HTTP API. Do not download a model or transmit resume text to a remote service automatically.
- If semantic matching is requested while no embedding provider is configured or healthy, complete the analysis with TF-IDF and taxonomy matching and record an explicit semantic-unavailable warning.
- A semantic similarity signal alone must never create `matched` status or evidence. It can only produce a review candidate with the original passage, source page/offset, similarity value, and provider/model metadata.
- Store method metadata and semantic review candidates in existing versioned JSON analysis payloads; no schema migration is required for this additive change.
- Keep explanations deterministic and derived from persisted analysis/evidence. No LLM may change matching outcomes.

## Implementation sequence

1. This audit and matching-methodology record.
2. Carefully expand the taxonomy with tested exact aliases.
3. Add embedding provider interface and optional Ollama adapter with unavailable fallback.
4. Add semantic review candidates to versioned matching output and persist metadata.
5. Add regression/evaluation tests, including false-match and unavailable-provider cases.
6. Add authenticated method/provider status and matching-intelligence APIs only where existing routes do not expose required data.
7. Apply the separate frontend prompt incrementally: first matching workspace, then comparison/analytics/history using real API output; extend existing candidate evidence, chat and model pages without duplicating routes.
8. Run backend and frontend checks; document what cannot be honestly verified (including live Ollama inference if no embedding model is installed).

## Frontend audit for the separate design prompt

The application is Next.js 16 App Router with React 19, TypeScript, CSS tokens in `frontend/src/app/globals.css`, an authenticated shell in `components.tsx`, and a centralized API client in `src/lib/api.ts`. Job workspace, candidate profile, embedded candidate comparison, recruiter chat, model management, batches, and settings already exist. There is no charting dependency, no frontend component test setup, and no actual notifications API. Evaluation reports are local artifacts without an authenticated report endpoint. New screens must not invent those capabilities or metrics.

The frontend implementation will reuse the existing shell/styles and prefer small CSS/SVG charts over adding a chart dependency. Required data that lacks a backend endpoint must be implemented server-side before it is shown in the UI.

## Implementation status

- Added the local Ollama embedding adapter for `embeddinggemma`, method availability and model-test APIs, optional combined analysis, review-only semantic passage suggestions, and explicit TF-IDF fallback metadata. Exact aliases are versioned under `resumeai-skills-v3`; uncertain synonym groups remain separate.
- Added authenticated job skill analytics, version/staleness details in analysis history, candidate profile route resolution, and retrieval of the committed synthetic evaluation report. Existing job-scoped candidate profile remains the source of full evidence and recruiter notes.
- Added matching, candidate comparison, skill analytics, evaluation, matching history, and hardware pages in the existing Next.js app. `/models` and `/ai-recruiter` reuse the existing model-management and recruiter-chat experiences. New pages use backend values and disclose when a probe or optional provider is unavailable.
- Verified: 81 backend tests passed; frontend lint, TypeScript, and 6 API client tests passed; the production build completed with all new routes generated; Ruff passed on the Phase 10 backend files.
- Not verified: no `embeddinggemma` model was installed and exercised against live resume text in this environment. The synthetic model test validates the local adapter contract only. Semantic suggestions remain unavailable until a recruiter explicitly installs and activates the local model. Synthetic relevance labels also require independent review and do not support hiring-outcome claims.
- Not added: recruiter-chat candidate-search/comparison tools, a live processing-worker heartbeat/queue-depth API, or a semantic benchmark. The UI does not claim these capabilities or invent values for them.

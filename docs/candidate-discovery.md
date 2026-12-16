# Candidate discovery and review

The job workspace adds server-side candidate filters, prioritized multi-column sorting, candidate comparison, saved filter presets, bulk review actions, and selected-result CSV export. It builds on the existing job, resume, application, analysis, note, audit, and duplicate-fingerprint records.

## Recruiter workflow

1. Open a job and select an analysis run. Run analysis first when you want taxonomy-skill filters; those filters read only the matching engine's persisted evidence, so sensitive lines are not searched as skill evidence.
2. Search resume text for a name, role, technology, project, or certification. Search terms flagged as sensitive are rejected. The search covers the candidate's extracted resume text, display name, identifier, and filename.
3. Combine processing, analysis, review status, review completion, evidence, duplicate, and review-group filters. Sort by up to two independent criteria, each with its own direction. The order is applied lexicographically and is never collapsed into a single score.
4. Save a browser-local filter preset by naming the current filters. Applying a preset and saving under a different name duplicates it; saving with the same name updates it. Presets are local to this browser and job.
5. Select candidates for a confirmed bulk status change, a review marker, a note, or CSV export. Select two to five rows in the current result view for comparison. Comparison shows evidence excerpts and links to each full candidate profile; it never names a winner.

## API

`GET /api/v1/jobs/{job_id}/candidates` accepts the existing `q`, `review_status`, `analysis_run_id`, `limit`, and `offset` parameters, plus:

- `skill` (repeatable; taxonomy canonical name or known alias)
- `processing_status`, `analysis_status`, and `reviewed`
- `duplicate_only`, `evidence`, and `review_group`
- repeatable `sort=field:asc|desc` values (up to four); the UI exposes the first two

Supported sort fields are `lexical_similarity`, `required_coverage`, `preferred_coverage`, `supported_requirements`, `experience_evidence`, `evidence_completeness`, `analysis_date`, `processing_status`, `review_status`, and `candidate_ref`. `supported_requirements` counts requirements the baseline marked as matched. `experience_evidence` counts skill mentions in a detected professional-experience section, not inferred years of work. `evidence_completeness` is the fraction of evaluable skill requirements with a complete explicit-mention match. Historical analyses have these extra values unset or zero until rerun. The response also includes the review group, taxonomy evidence, review marker, duplicate reference, and matching dimensions.

`POST /api/v1/jobs/{job_id}/candidates/bulk-action` supports `status`, `mark_reviewed`, and `note` actions for 1–100 application IDs belonging to the selected job. Status changes, review markers, and notes create audit events. Selected export uses the existing CSV endpoint with repeatable `application_ids`.

`GET /api/v1/matching/skill-taxonomy` returns the versioned canonical skills and aliases. Matching runs include the taxonomy version in their input fingerprint metadata.

## Review groups and limits

- **Strong documented coverage:** weighted required-skill mention coverage is at least 70%.
- **Partial documented coverage:** weighted required-skill mention coverage is greater than zero and below 70%.
- **Relevant evidence requiring verification:** no required-skill mention matched, but TF-IDF found lexical overlap with the job text. This group asks for manual evidence review; it is not a relevance or hiring conclusion.
- **Insufficient evidence available:** no required requirements could be evaluated, or the baseline found neither required-skill mentions nor lexical overlap.
- **Analysis incomplete:** no complete analysis exists for the selected run.

Coverage records explicit mentions and does not establish skill proficiency. TF-IDF measures lexical overlap and may miss relevant paraphrases. Missing evidence is not evidence of missing ability. The review groups are for organizing human review only; they never reject or rank candidates automatically.

The existing exact document SHA-256 duplicate check is supplemented after extraction with a bounded comparison against up to 200 recent resumes in the same job. The worker flags normalized five-token-shingle Jaccard similarity of at least 0.90 as a possible duplicate. This can find formatting or metadata variations, but it is not a near-duplicate guarantee. Duplicate records remain intact and must be reviewed manually.

The current parser does not reliably normalize total years of experience, degree fields, graduation dates, or certifications into structured values. These stay unknown unless a recruiter reviews the source resume. Search can locate text, and the candidate profile links to extracted pages and the original file. The system does not calculate experience duration from uncertain dates.

No sentence-embedding model or supervised relevance classifier is enabled. The repository does not have independent labelled data that would justify presenting those approaches as validated. Recruiter shortlisting decisions are not training labels. Natural-language search and automated learning from recruiter feedback remain future work.

## Database migration

Apply the new migration before using the persistent review marker and analysis sort dimensions:

```powershell
python -m alembic upgrade head
```

The new review marker fields are nullable, preserving existing applications. The added analysis dimensions use a zero default or remain unknown for earlier runs until those candidates are reanalyzed.

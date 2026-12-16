# Job matching schema design

## Existing integration points

ResumeAI already provides a validated `ResumeCDM` with skill evidence, page and offset references, source fingerprints and immutable `CDMSnapshot` revisions. Jobs and recruiter requirements are stored in `jobs` and `job_requirements`. The existing matcher in `app.matching.analysis` calculates TF-IDF similarity separately from required/preferred mention coverage and evidence. This implementation extends those components; it does not create a second matcher or infer a hiring score.

## Job schema

`JobMatchingSchema` is a Pydantic validated, versioned snapshot persisted in `job_matching_schemas`. Each row captures the job revision, source fingerprint, schema JSON, provider/model/prompt metadata and validation status. Requirement rows preserve exact recruiter wording, required/preferred kind and importance. A skill is canonicalized only when the existing explicit taxonomy recognizes it; otherwise the original text stays visible and is unevaluable. Unknown seniority, location and work mode remain null.

Job edits change the source fingerprint. The next matching run creates a new immutable schema revision. Past analyses keep their foreign key to the schema revision used and the Resume CDM snapshot revision. No overall score or hiring probability is produced.

## Gemma and review

`POST /api/v1/jobs/{job_id}/matching-schema/extract` invokes the already-configured local Ollama model and returns a draft only. No model is downloaded or schema persisted by this call. Recruiters inspect/edit the JSON in the job workspace and explicitly save using `POST /api/v1/jobs/{job_id}/matching-schema`. Validation checks source fingerprint, exact requirement retention, required/preferred labels, canonical skill taxonomy and allowed aliases. If the local model is not configured or its output is invalid, deterministic job schema generation and matching continue to work.

## Limitations

The current matcher evaluates taxonomy-backed skill mentions and TF-IDF text similarity. Explicit mention does not demonstrate proficiency. Experience, education, certification, work-mode and responsibility matching are currently disabled/not evaluable even where the job schema preserves source lines; no missing qualification is inferred. Analyses do not become a prediction or employment decision. Recruiters must inspect original evidence and make decisions themselves.

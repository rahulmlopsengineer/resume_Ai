# Phase 11 audit and implementation plan

## Baseline

- Backend test baseline: 81 passed when `RATE_LIMIT_PER_MINUTE=10000` is set for the test process. With the default 120/minute limit, four tests hit the process-wide in-memory TestClient limiter after earlier tests; 77 passed. This is test isolation/rate-limit interaction, not a matching failure.
- Frontend baseline: 6 API client tests passed; ESLint and TypeScript checks passed.
- No real applicant documents are part of the evaluation repository. The available evaluation data has seven synthetic resumes, two synthetic jobs, provisional author-written labels, and no independent adjudication or train/validation/test split. Existing 100% skill/span scores are limited to the fixed synthetic examples and must not be presented as accuracy on applicants.

## Highest-impact findings

1. **TF-IDF varies across analysis chunks.** The run service selects at most `batch_size` unanalysed resumes and passes only that chunk to `analyze_job_resumes`. The vectorizer is fitted on the job plus those chunk resumes. A later chunk therefore gets different vocabulary/IDF weights, while results from all chunks are shown as one run. The vectorizer docstring and evaluation runner instead describe/compute one job corpus. This makes the run's lexical similarities incomparable across batches.
2. **Skill matching ignores negation.** Phrase extraction records positive skill evidence for text such as “no experience with Python” and “not familiar with Python.” That can mark a required mention as found even when the source sentence explicitly negates it.
3. **Two persisted fields are misleadingly named.** `experience_evidence_count` is derived from skill mentions whose section is `professional_experience`, rather than structured work-history evidence. `evidence_completeness` is a supported-skill-requirements/evaluable-skill-requirements ratio. Existing UI sort labels expose these as experience evidence and evidence completeness.
4. **Evaluation does not test these defects.** The committed report has skill/span metrics and synthetic retrieval for TF-IDF and required-skill coverage. It does not include chunk-invariance, negation false positives, semantic false-match rate, or a holdout split. Semantic matching is unavailable without an explicitly installed local model, and its current threshold is uncalibrated.
5. **Navigation exposes advanced pages at the same level as recruiter tasks.** The sidebar has 14 links. Model Management exposes eight tabs and technical controls; Settings only covers the API base/token. The cross-job Candidates page makes one request per job and caps each job at 100 records, while the job workspace already provides server pagination and deeper evidence.
6. **Matching UI uses technical and ambiguous metrics.** Candidate tables display coverage/similarity percentages and internal review-group terms. These are retrieval signals, not a qualification or hiring score. Existing profile pages have traceable requirement evidence and should remain the detailed review surface.

## Changes introduced

- Version the TF-IDF implementation and make every analysis chunk in a run use one reproducible full-job corpus. Persist the corpus fingerprint in each chunk and reject continuation if the corpus changed, so one run cannot silently mix vector spaces.
- Detect common, explicit negative skill statements. Keep their source spans as negative-context evidence, exclude them from positive skill coverage, and route the requirement to manual review instead of declaring the skill absent or matched. Do not infer proficiency from either positive or negative mentions.
- Use structured resume section evidence for experience counts and stop presenting the legacy completeness ratio as a general completeness measure. Preserve historical JSON fields/API compatibility where practical.
- Extend the synthetic evaluation with chunk-invariance and negation probes, keep labels explicitly provisional, and report the methods and limitations separately. Do not claim accuracy gains from this data.
- Reduce primary navigation to Overview, Jobs, Candidates, AI Recruiter, and Settings. Put batch upload with the job workflow and provide an Advanced Tools area from Settings for technical pages.
- Simplify candidate results toward human-readable evidence states and retain the existing candidate profile as the evidence/review destination. Keep the model installation behavior explicit and advanced settings out of the recruiter’s everyday path.

## Phase 11 implementation record

- TF-IDF now fits on the complete eligible job corpus for every analysis chunk. Each persisted analysis includes the same corpus fingerprint. Continuing a run returns HTTP 409 when the eligible corpus changes or when an older algorithm run has no corpus fingerprint. Start a fresh run to analyze a changed corpus. Algorithm metadata is `tfidf-cosine-v2`.
- Added conservative explicit-negation cues such as “no experience with Python” and “not familiar with Python.” Such passages are preserved under requirement `negative_evidence`, excluded from positive skill coverage, and excluded from semantic candidate suggestions. Matching always re-extracts polarity-aware evidence from source pages, including for older CDM snapshots. This is a limited rule-based cue list, not general natural-language understanding.
- Experience section counts now come from structured work-history entries. The legacy `evidence_completeness` field stays in the API/database for compatibility but is stored as null and no longer appears as a candidate sort/display measure.
- Added a fixed, disjoint development/validation/test assignment manifest and report slices. The existing seven synthetic resumes and provisional labels are unchanged. The benchmark output remains descriptive: TF-IDF has no learned parameters, and these tiny partitions are not evidence of independent generalization or real-world accuracy.
- Primary navigation is now Overview, Jobs, Candidates, AI Recruiter, and Settings. Settings links to Advanced tools. Model management keeps Overview, Model library, and OCR management visible; its five diagnostic/configuration tabs are grouped under Advanced model tools. The Candidates page fetches one selected job using server-side search and pagination instead of requesting the first 100 candidates for every job. It shows requirement evidence counts and directs reviewers to the candidate detail view.
- No model was downloaded; there is no new model dependency or migration.

## Post-change verification

- Full backend suite: 83 passed with `RATE_LIMIT_PER_MINUTE=10000` set only for this test process. This includes new regressions for negation, chunk score invariance, corpus changes, and split integrity.
- Frontend: 6 tests passed; ESLint and TypeScript checks passed.
- Generated report: `backend/evaluation/reports/phase11-baseline.json`. It reports 100% synthetic skill/span metrics across the fixed examples and high synthetic retrieval values, with the provisional-label and non-generalization caveat recorded in the report. These values do not demonstrate applicant accuracy or an improvement over the prior version.
- Real-applicant validation, independent human adjudication, semantic false-match rate, and hardware throughput remain unmeasured.

## Not measurable in this repository

- Real-applicant precision/recall, hiring outcomes, and semantic false-match rate need an independently reviewed, appropriately licensed dataset. No such labels are present, so Phase 11 will only add synthetic regression probes and will not claim real-world accuracy improvement.
- Hardware throughput and memory changes require a representative machine and installed local models. No model will be downloaded automatically for this phase.

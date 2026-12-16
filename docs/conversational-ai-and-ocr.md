# Conversational candidate discovery and OCR

## Recruiter assistant flow

1. Open a job workspace and choose **Ask by role**.
2. Describe job-related skills or documented evidence in ordinary language.
3. Review the draft. Follow-up messages update the current criteria. Unsupported taxonomy terms are unresolved; ask again to clarify them. Education, certifications, project relevance, and experience duration are shown for manual review and cannot automatically remove candidates.
4. Choose **Review and apply filters** and confirm the criteria. ResumeAI writes a versioned analysis run using the existing matching engine.
5. Inspect separate required mention coverage, preferred mention coverage, lexical TF-IDF similarity, and linked resume evidence. Section-presence filters only confirm that extracted source text appears under a section heading; they do not assess quality or relevance. Search, compare, update human review status, clear conversational filters, and export selected records as needed.

This is candidate discovery support, not an employee-success prediction or hiring recommendation. A skill mention does not establish proficiency, and absent evidence does not establish inability. Recruiters remain responsible for reviewing original evidence and making decisions.

## Language model configuration

No language model is required. Without all three settings below, the local deterministic interpreter is used:

```dotenv
LLM_BASE_URL=
LLM_API_KEY=
LLM_MODEL=
LLM_REQUEST_TIMEOUT_SECONDS=20
```

When configured, `LLM_BASE_URL` is the base URL for an OpenAI-compatible API (the service appends `/chat/completions`). The API key stays on the backend. The outbound request contains the new recruiter message, recruiter-authored conversation history, current filter draft, and job ID. It does **not** contain resume files, extracted resume text, candidate names, or candidate identifiers. Recruiter messages that match the sensitive/personal-data guard are not sent. Configure a provider and data-handling terms appropriate for your organization; do not put secrets in frontend environment variables.

The prompt is version controlled at `backend/app/prompts/recruiter_filter_interpreter_v1.txt`. Model output is schema-validated, limited to the supported skill taxonomy and sort fields, and falls back to deterministic interpretation if the provider fails or returns invalid output. Draft creation and filter application are audited. Applying filters creates a separate matching run; it does not modify saved job requirements.

## OCRia via LiteParse (optional)

The default `RESUME_OCR_BACKEND=legacy` retains the existing local PDF and DOCX extraction. Install the optional Python package from the repository root:

```powershell
python -m pip install -e ".[dev,ocr]"
```

Set this in backend `.env`:

```dotenv
RESUME_OCR_BACKEND=ocria-nano
```

Restart the backend after changing `.env`. The Model Management → OCR management panel can select a provider for the running backend, install/remove OCRia, inspect verification/health, list OCR jobs and queue a reprocessing check for a resume you own. The first model download requires the model administrator token and an explicit confirmation. LiteParse downloads the weights and ONNX Runtime through its native `models.pull("ocria-nano")` manager; LiteParse verifies the model files. The weights are not bundled or downloaded at startup. Set `LITEPARSE_MODEL_DIR` to an absolute local directory if you want to choose where model files live (default: `%LOCALAPPDATA%\liteparse\models` on Windows).

With `RESUME_OCR_BACKEND=ocria-nano`, ResumeAI first extracts embedded PDF text through pypdf, then sends only pages with fewer than `OCR_MINIMUM_PAGE_TEXT_CHARS` to local OCRia. This also handles mixed digital/scanned PDFs page by page. Source page numbers are retained. Each stored page includes text offsets, provider and model version; confidence is stored only if LiteParse supplies it. Provider, extraction time, version, CPU time, and process-memory delta are recorded in the CDM extraction metadata. OCR stays inside the existing background worker, with one concurrent OCR slot by default. LiteParse runs in a child process controlled by `OCR_PROCESSING_TIMEOUT_SECONDS`; a hung OCR process is terminated, and the existing worker retries processing failures. Health checks do not call Ollama.

Digital PDFs continue to process through pypdf if the optional OCR package or weights are absent. A low-text page that needs OCR fails with a specific processing error if LiteParse/model files are unavailable; it is not reported as a successful OCR extraction. DOCX parsing remains unchanged. OCRia-nano-1.5 is the model used by LiteParse 2.23+; local OCR is not sent to a hosted OCR service.

The authenticated endpoints are `/api/v1/ocr/health`, `/providers`, `/models`, `/models/status`, `/models/install`, `/test`, and `/jobs`. Model installation/removal and provider changes also require `X-Model-Admin-Token`. The provider choice is persisted in the existing model feature settings, so the separate background worker sees it. `POST /ocr/test` accepts an owned `resume_id`, requeues it through the existing worker, and lets you inspect completion at `GET /api/v1/ocr/test/{task_id}`. Use only synthetic or authorized applicant files for this check.

## Validation

From the repository root, run:

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -q
cd frontend
npm run lint
npx tsc --noEmit
```

To check the optional OCR dependency without downloading model weights, install the `ocr` extra and run the parser tests with `RESUME_OCR_BACKEND=tesseract`; the installed OCR runtime is needed for end-to-end scanned-PDF OCR. Test the LLM connection only with synthetic recruiter messages and a provider approved for that data.

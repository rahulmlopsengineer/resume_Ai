# Local AI Runtime

ResumeAI uses Ollama for optional local recruiter assistance. The existing scikit-learn TF-IDF and skill evidence matching pipeline remains the candidate matching engine. Local language-model output is not a hiring score and does not rank candidates.

## Runtime status and APIs

With a recruiter bearer token, inspect `GET /api/v1/llm/health`, `GET /api/v1/llm/config`, and `GET /api/v1/models/resources`. Use `POST /api/v1/llm/generate` for a real local request; it accepts `prompt`, optional catalog `model_id`, optional owned `job_id`, `temperature`, and `context_length`. `POST /api/v1/llm/generate/stream` returns SSE events (`token`, `done`, or `error`). `POST /api/v1/llm/test` performs a real inference. All routes require recruiter authentication; explicit load/unload routes also require `X-Model-Admin-Token`.

The runtime uses a pooled HTTP client, allows requests up to 180 seconds by default (configurable through 600 seconds), limits each model to its configured concurrency (default 1, max 4), rejects model switching while another model is marked loaded, and prevents unload while requests are active. Hardware measurements come from OS and provider probes; missing metrics remain unavailable. This scheduler is process-local, so run one API worker when using its limits. Ollama controls CPU/GPU placement; ResumeAI records an execution preference but does not claim to force GPU placement unless Ollama supports that option.

Job context uses the sanitized job CDM requirements only. Candidate resume text and identity/contact data are not passed to this LLM feature. The model may draft interpretations, but recruiter confirmation is required before applying filters.

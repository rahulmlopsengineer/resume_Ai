# Local job requirement extraction

The authenticated `POST /api/v1/jobs/{job_id}/matching-schema/extract` endpoint uses the model configured for recruiter chat or natural-language filtering through the existing Ollama adapter. It returns a proposed JSON schema, model identity and prompt version. The proposal is not written to the database until a recruiter reviews and saves it through `POST /api/v1/jobs/{job_id}/matching-schema`.

The extractor is optional. The deterministic schema is created at job creation and is regenerated when a changed job is next analyzed. If Ollama is unavailable, standard matching continues. The API does not download models. The configured local model should be Gemma for Gemma-powered extraction; the endpoint reports which model produced a draft. Validation refuses to change or drop recruiter-entered requirements, change required/preferred labels, or use unapproved taxonomy aliases.

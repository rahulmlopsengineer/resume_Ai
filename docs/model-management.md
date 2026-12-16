# Model Management

ResumeAI's model catalog distinguishes bundled TF-IDF matching from optional Ollama models. The current Ollama catalog includes Gemma 3 1B and 4B; their identifiers and size estimates are catalog metadata and may change upstream. Check live service and installed tags via `/api/v1/models/health` and `/api/v1/models`. The installed Ollama CLI and a running local API are separate states.

Model pulls are persisted in `model_install_tasks`; progress comes from actual Ollama pull events. Use the authenticated install-task endpoints for task detail, and the UI for download history, cancel, retry, model activation, load/unload, and synthetic inference test.

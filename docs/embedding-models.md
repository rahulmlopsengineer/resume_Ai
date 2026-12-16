# Embedding Models

ResumeAI has an optional provider interface for local Ollama embeddings. The `embeddinggemma` model can be installed and enabled explicitly through Model Management for `semantic_matching`; no download happens automatically. The adapter uses Ollama's local `/api/embed` endpoint. The model's installed digest and tag are recorded with each analysis when the local service reports them.

Semantic output is intentionally a separate recruiter-review signal. A passage that crosses the configured threshold is shown as a source passage to inspect; similarity does not mark a skill as matched, establish proficiency, or create evidence. The default 0.72 threshold is an uncalibrated review trigger, not confidence. If the provider is not configured or fails, TF-IDF and exact taxonomy matching still complete and persist with a warning.

The canonical taxonomy is `resumeai-skills-v3`. It adds tested exact aliases for NLP, CI/CD, and REST API wording. `Machine Learning` and `ML` remain unresolved pending reviewed labels. PyTorch is not treated as synonymous with deep learning. Synthetic v2 fixtures cover alias boundaries; they are not a real-world semantic accuracy benchmark.

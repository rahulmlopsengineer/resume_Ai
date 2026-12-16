# Resource Optimization and Runtime Limits

- Keep the existing TF-IDF baseline active; it does not load a large neural model.
- The model catalog distinguishes installed Ollama models from catalog entries. Installation requires an explicit administrator action and provider streamed progress.
- Ollama model-store free-space preflight uses the catalog size estimate plus 20% headroom. Estimates can differ from actual quantized/shared layer sizes.
- Known insufficient available RAM blocks activation. Different Ollama model IDs cannot be active across separate features at the same time; using the same installed model for both supported features is allowed.
- Context length, inference timeout, temperature, and keep-alive are configurable on the active model. Requests use the configured keep-alive policy and Ollama can load/unload models according to that policy.
- Ollama `/api/ps` reports currently loaded models. CPU and GPU utilization are only shown when local telemetry can read them.

Current limitations: ResumeAI does not maintain a per-request concurrency-aware GPU/VRAM reservation, auto-unload a model while another request is active, or enforce a memory budget based on KV-cache/context estimates. Activation checks RAM estimates, not measured VRAM suitability. Embedding inference and integrated Tesseract/PaddleOCR are not implemented. No benchmark result is inferred from hardware specs. These should be addressed before multi-user/high-concurrency deployment.

# Hardware Detection and Requirements

`GET /api/v1/models/hardware` probes host CPU, RAM, storage, Ollama, and NVIDIA details when `nvidia-smi` is available. `GET /api/v1/models/resources` adds active local model bindings. The dashboard renders absent GPU, VRAM, utilization, or version values as unavailable.

CPU count/name, RAM totals/available bytes, disk totals/free bytes, Ollama version, NVIDIA GPU/driver/CUDA version, and VRAM/utilization are direct local probes. `nvidia-smi` does not prove that a particular PyTorch/CUDA inference runtime is installed; the current Ollama models use Ollama's runtime and may fall back to CPU.

The current Gemma registry gives catalog RAM and size estimates, not guaranteed performance or a promise that weights fit entirely in VRAM. Install is blocked when measured Ollama model-store disk space is below estimated model size plus 20%. Activation is blocked only when known current available RAM is below the catalog minimum; unknown metrics remain unknown. Model recommendations do not use the developer's stated hardware as live measurements.

Tesseract executable/version, PaddleOCR Python package, and LiteParse package/configuration are reported as detections through the model health endpoint. Detection is not parser integration. Resume extraction continues to use the configured existing parser. Semantic embedding models and OCR backends are not installed automatically.

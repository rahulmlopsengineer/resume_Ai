# Resource Management

ResumeAI reports OS RAM/disk and available NVIDIA telemetry only when probes succeed. VRAM values and GPU load are not inferred from model size. Gemma catalog requirements are approximate; context size, quantization, CPU offload, other processes, and Ollama versions affect actual use.

Before an explicit load, the API checks the model catalog's RAM floor, confirms installation, and refuses to load beside another resident Ollama model. Inference concurrency defaults to one and is configurable from one to four. An active request prevents unload. Ollama `keep_alive` governs idle residency. If allocation fails, reduce context, close other workloads, or use Ollama's supported CPU behavior. The execution preference in settings is recorded for orchestration; Ollama remains responsible for device placement.

Limits are in-process. Use a single backend worker to preserve request and lifecycle coordination. The runtime snapshot exposes active requests and measured latest inference duration; it does not claim GPU reservation.

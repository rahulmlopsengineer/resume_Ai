# Model Installation

Models are installed through Ollama's supported API. ResumeAI does not write into Ollama's model store directly. Installation is initiated only by an administrator action in Model Management; automated tests never download weights.

1. Check `/api/v1/llm/health` and available disk/RAM on `/api/v1/models/resources`.
2. Review the catalog estimates and hardware compatibility. Estimates are not guarantees.
3. Connect the configured model administrator credential and explicitly select Download.
4. Follow the actual Ollama pull event progress in Downloads. Unknown sizes, speed, and ETA remain unavailable.
5. Run the synthetic model test before activating a feature.

Ollama does not expose pause/resume for the pull API used here. ResumeAI exposes cancel and retry, and Ollama may retain shared layers after cancellation. Never mark a model verified or tested without a successful provider inventory and real inference.

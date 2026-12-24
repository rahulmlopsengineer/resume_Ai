# ResumeAI Local Companion (Windows)

Lightweight local companion service that connects the ResumeAI web application (local or Vercel-hosted) to your computer's local Ollama runtime without exposing Ollama to the public internet.

## Why a Local Companion?
- A Vercel-hosted FastAPI/Next.js backend cannot reach `127.0.0.1` on your laptop, and should never store local model binaries.
- The Local Companion runs strictly on `127.0.0.1:43110` on your Windows machine, detects hardware, streams real Ollama pull progress via SSE, and authenticates browser requests with a pairing code and origin allowlist.

## Windows Installation & Startup
1. Install [Ollama for Windows](https://ollama.com/download) and verify it is running (`ollama serve` or Ollama tray app).
2. Install the companion dependencies once:
   ```powershell
   cd local-companion
   .\install-windows.ps1
   ```
3. Start the companion (or double-click `start-companion.bat`):
   ```powershell
   .\start-companion.ps1
   ```
4. Open `http://127.0.0.1:43110/` to view your 6-digit pairing code. If using a Vercel HTTPS deployment (e.g. `https://resumeai.vercel.app`), authorize that origin on `http://127.0.0.1:43110/` or set `COMPANION_ALLOWED_ORIGINS=https://resumeai.vercel.app`.
5. In ResumeAI under **Settings → AI Models**, enter the pairing code to connect your local Ollama runtime.

## Browser HTTPS → Localhost Notes
- Chrome and Microsoft Edge treat `http://127.0.0.1` as a potentially trustworthy origin and send Private Network Access (`Access-Control-Request-Private-Network`) preflights, which this companion explicitly answers for paired origins only.
- Safari and some strict content blockers block HTTPS pages from fetching `http://127.0.0.1`. On Windows, Chrome or Edge is recommended for Vercel-to-local companion pairing.

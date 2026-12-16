# Ollama Setup (Windows PowerShell)

Install Ollama from its official site if needed. ResumeAI does not install software automatically. Open PowerShell and run:

```powershell
ollama --version
ollama serve
```

Leave `ollama serve` running in that terminal (or start the installed Ollama desktop app). In a second terminal check the API:

```powershell
Invoke-RestMethod http://127.0.0.1:11434/api/version
ollama list
```

The backend defaults to `OLLAMA_BASE_URL=http://127.0.0.1:11434`. Configure a different trusted endpoint in the backend environment and restart it. Local inference is the default; no cloud AI endpoint is called by the local runtime.

## Verify a model manually

The catalog sizes are current estimates; inspect the registry and installed metadata before deciding. Gemma 3 1B's standard tag currently maps to the Q4_K_M 806 MB variant (32K context); Gemma 3 4B's standard tag maps to Q4_K_M 3.4 GB (128K context). These are storage sizes, not full runtime RAM/VRAM requirements.

After explicitly deciding to download, these are the PowerShell commands:

```powershell
ollama pull gemma3:1b
ollama list
ollama show gemma3:1b
ollama run gemma3:1b
```

To remove the model through Ollama's supported command after confirming it is unused:

```powershell
ollama rm gemma3:1b
```

ResumeAI model installation uses the Model Management page, which tracks actual pull events. Model activation, configuration, load/unload, and synthetic tests are available there after entering the administrator credential. To inspect current system/runtime metrics in the API, open `/docs` and call authenticated `GET /api/v1/models/resources`.

For a different local service address, set `OLLAMA_BASE_URL` in the backend environment, for example `OLLAMA_BASE_URL=http://127.0.0.1:11434`, then restart the API. Do not point it at an untrusted network.

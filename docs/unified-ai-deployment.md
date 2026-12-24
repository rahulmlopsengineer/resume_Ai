# ResumeAI Unified AI & Deployment Guide

## 1. Local Development
1. Backend:
   - Copy `.env.example` to `.env`, set `INGESTION_API_TOKEN` and `AI_CREDENTIALS_SECRET` (random 32+ char strings), keep `DEPLOYMENT_MODE=local`.
   - Run `alembic upgrade head`.
   - Start API: `uvicorn app.main:app --reload --app-dir backend`
   - Start worker: `python -m app.worker`
2. Local Companion (Windows):
   - Install Ollama for Windows (`https://ollama.com/download`).
   - Run `local-companion\install-windows.ps1` then `local-companion\start-companion.ps1` (or `start-companion.bat`).
   - Companion listens only on `http://127.0.0.1:43110`.
3. Frontend:
   - `cd frontend && npm install && npm run dev`
   - Open `http://localhost:3000/settings/ai-models`.

## 2. Vercel + Cloud FastAPI Deployment
- **Vercel (Frontend only)**:
  - Root directory: `frontend`
  - Environment variable: `NEXT_PUBLIC_API_BASE_URL=https://<your-fastapi-host>/api/v1`
  - Never set `GROQ_API_KEY` or `INGESTION_API_TOKEN` in `NEXT_PUBLIC_*` variables.
  - Vercel never stores or downloads local AI model weights.
- **FastAPI Backend (Render / Railway / Fly / Cloud VM)**:
  - `APP_ENV=production`
  - `DEPLOYMENT_MODE=cloud`
  - `AUTH_MODE=multi_user`
  - `DATABASE_URL=postgresql+psycopg://...`
  - `FRONTEND_URL=https://<your-app>.vercel.app`
  - `ALLOWED_FRONTEND_ORIGINS=https://<your-app>.vercel.app`
  - `INGESTION_API_TOKEN=<random-32+-chars>`
  - `AUTH_SIGNING_SECRET=<random-32+-chars>`
  - `AI_CREDENTIALS_SECRET=<random-32+-chars>`
  - `AI_CREDENTIALS_PREVIOUS_SECRETS=` (optional comma-separated prior secrets during key rotation)
  - Run `alembic upgrade head` before starting `uvicorn app.main:app` and `python -m app.worker`.
- **Pairing Local Companion with Vercel**:
  - Open `http://127.0.0.1:43110/` locally on Windows, authorize `https://<your-app>.vercel.app`, and enter the 6-digit pairing code in **Settings → AI Models**.

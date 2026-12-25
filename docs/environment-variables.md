# Environment variables

The application reads environment variables and a local `.env` file. Do not commit `.env`; use the deployment platform's secret manager in hosted environments. `.env.example` contains placeholders only.

| Variable | Purpose | Production requirement |
|---|---|---|
| `APP_ENV` | `development`, `test`, or `production` | Set `production` |
| `DATABASE_URL` | SQLAlchemy database URI | PostgreSQL required |
| `INGESTION_API_TOKEN` | Shared bearer token for the configured recruiter | At least 32 random characters; rotate/redeploy on compromise |
| `INGESTION_USER_ID` | UUID for the configured single user | Valid UUID |
| `FRONTEND_URL` | Exact CORS origin | HTTPS origin |
| `STORAGE_PROVIDER` | `local` or `s3` | Choose explicitly |
| `RESUME_STORAGE_DIR` | Local private storage directory | Persistent, private volume for local provider |
| `LOG_LEVEL` | Application log verbosity | Usually `INFO` |
| `STORAGE_BUCKET`, `STORAGE_REGION` | S3-compatible bucket name and region (`auto` for Tigris or Cloudflare R2) | Required when `STORAGE_PROVIDER=s3` |
| `STORAGE_ENDPOINT_URL` | Optional S3-compatible HTTPS endpoint (`https://t3.storage.dev` or `https://fly.storage.tigris.dev` for Tigris; `https://<account>.r2.cloudflarestorage.com` for R2; omit for AWS S3) | Optional; required for Tigris/R2 |
| `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY` | S3/Tigris/R2 credentials (`tid_...` / `tsec_...` for Tigris) | Prefer IAM role on AWS; required for Render with Tigris/R2; never expose to frontend |
| `MAX_UPLOAD_FILES`, `MAX_UPLOAD_BYTES`, `MAX_REQUEST_BODY_BYTES` | File count, per-file and total request limits | Tune to host limits |
| `MAX_DOCUMENT_PAGES`, `MAX_DOCX_UNCOMPRESSED_BYTES` | Parser safety bounds | Tune conservatively |
| `MAX_TASK_ATTEMPTS`, `TASK_RETRY_BASE_SECONDS`, `WORKER_TASK_TIMEOUT_SECONDS` | Worker retries and lease expiry | Monitor task age/failure |
| `RATE_LIMIT_PER_MINUTE` | Per-process API rate limit | Use an edge gateway for distributed limits |
| `RESUME_RETENTION_DAYS` | Online resume content retention | Review and configure |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Compose-local PostgreSQL credentials | Use random secret; never reuse in hosted production |
| `NEXT_PUBLIC_API_BASE_URL` | Public browser API endpoint baked into the frontend build | Public URL only; never a secret |
| `OLLAMA_BASE_URL` | Backend connection to a local Ollama service | Keep local by default; never expose a model-admin token |
| `OLLAMA_MODELS` | Ollama's local model directory; also used by storage preflight | Set this on both Ollama and backend processes when using a custom store |
| `MODEL_ADMIN_API_TOKEN` | Separate model-installation and lifecycle credential | Keep outside source control; use a long random value |

LLM_BASE_URL configures an optional OpenAI-compatible chat API base URL (the app appends /chat/completions). LLM_API_KEY is the provider secret; LLM_MODEL is the provider model identifier. LLM_REQUEST_TIMEOUT_SECONDS must be from 1 to 120. For hosting, inject the key from a secret manager. Never define it as a NEXT_PUBLIC variable or send it to the browser.

Rotate the bearer token by generating a new random value, updating the secret manager, restarting API/worker, and reconnecting the browser. This revokes all users simultaneously because the token is shared. Individual revocation requires real user/session authentication, which is not yet implemented.

# Deployment

## Local Docker demo

Requirements: Docker Compose plugin and a modern Docker Engine. From the repository root:

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(40))"
```

Put the generated value in `.env` as `INGESTION_API_TOKEN`; replace the PostgreSQL password placeholder too. The `.env.example` values are development-only. Then:

```powershell
docker compose build
docker compose run --rm api alembic upgrade head
docker compose up -d
docker compose ps
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/ready
```

Open `http://localhost:3000`, enter the token in the browser session, and use the dashboard. The API and frontend ports bind to loopback. This compose file is for local/demo use; it does not configure TLS, a public reverse proxy, managed secret delivery, or cloud backups.

### Optional hosted model API key

The recruiter assistant can call an OpenAI-compatible chat endpoint. Set LLM_BASE_URL to the provider API base ending before /chat/completions, LLM_MODEL to a model enabled for your account, and LLM_API_KEY in the protected project .env for a local Compose demo. Compose passes this key to the API container only and explicitly leaves it empty in the worker. Do not put it in frontend variables or commit it. Hosted deployments should inject it from the provider secret manager.

This setting applies to conversational recruiter requests only. The current Gemma/Ollama model management, local embeddings, and OCR model paths do not use this hosted key. Resume contents are not included in the cloud assistant request; recruiter-authored chat text, filter criteria, and job context are sent to the configured provider. Confirm the provider data terms before enabling it.

## Small early-stage hosted deployment

Use one modest Linux VM or container host with a TLS reverse proxy, one API container, one worker container, managed PostgreSQL, and private S3-compatible object storage. Keep PostgreSQL and object storage off the public network. The UI can run on the same host or a static/Node-capable frontend service. This keeps the SQL queue and current worker design without introducing Redis or Kubernetes. Set `APP_ENV=production`, a long random `INGESTION_API_TOKEN`, an HTTPS `FRONTEND_URL`, a PostgreSQL `DATABASE_URL`, and private storage settings through the host's secret manager. Configure the S3 account to block public access and grant only object read/write/delete permissions to this application. Build `NEXT_PUBLIC_API_BASE_URL` as a public URL; it is a public endpoint, never a credential.

No provider pricing is stated here. Compare current official pricing and terms before selecting a provider; free tiers and quotas can change. A production rollout also needs real individual authentication before serving more than one trusted recruiter.

For a hosted rollout, terminate TLS at a trusted proxy, expose only the frontend and proxy, configure CORS to the exact HTTPS frontend origin, overwrite forwarded headers at the proxy, and pass only proxy IPs as trusted proxy addresses if proxy-header support is enabled. Do not publish the database port. Provide `APP_ENV=production` and all required production settings via the hosting platform. Apply migrations as a release step before switching application traffic:

```sh
alembic upgrade head
```

The GitHub Actions workflow builds and verifies images but has no deployment job. Add a deploy job only after selecting a provider and configuring repository secrets and an explicit protected environment.

Local Ollama model files are managed outside the application repository and container image. In Docker development, run Ollama on the host or as a separately managed local service, persist its model directory outside the container layer, and point the API at it using `OLLAMA_BASE_URL`. For custom storage, set `OLLAMA_MODELS` for both the Ollama process and backend so installation preflight measures the intended volume. Do not mount a user's model cache into a public hosted environment without an explicit privacy and access policy.

## Back up and restore

PostgreSQL backup:

```sh
pg_dump --format=custom --no-owner "$DATABASE_URL" > resumeai-$(date -u +%Y%m%dT%H%M%SZ).dump
```

Restore into a separate empty database first:

```sh
createdb resumeai_restore_check
pg_restore --no-owner --dbname "$RESTORE_DATABASE_URL" resumeai.dump
```

For local volume storage, stop the API and worker, take an encrypted volume snapshot or archive, then restart. For S3, use private bucket versioning/lifecycle and account-level backup policy. Restore both database and corresponding object data to a restricted test environment and verify file reads, extraction rows, and matching history before recovery. Backups can retain deleted applicant data beyond the online retention period; define backup expiry and deletion controls with the storage provider.

## Deployment checklist

- [ ] Real individual authentication and role/tenant policy selected before public use.
- [ ] HTTPS frontend and trusted reverse proxy configured.
- [ ] PostgreSQL and private object storage credentials delivered from a secret manager.
- [ ] Bucket public access blocked; IAM permissions limited to the application.
- [ ] Production settings validated and no development `.env` deployed.
- [ ] Fresh database migration and restore drill completed.
- [ ] API, worker, and frontend images built from the release revision.
- [ ] Health/readiness, log retention, alerting, and backup expiry configured.
- [ ] Data retention period reviewed for the intended operating context.
- [ ] Security and load review performed for the selected provider and network.

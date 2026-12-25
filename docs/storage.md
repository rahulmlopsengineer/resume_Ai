# Resume storage

`STORAGE_PROVIDER=local` uses `RESUME_STORAGE_DIR`, which must be outside the frontend public tree and writable only by the service account. Random UUID keys are used instead of browser filenames; files are created with owner-only permissions where supported. Local storage is useful for development and a single host with encrypted persistent disks.

`STORAGE_PROVIDER=s3` uses the optional boto3 adapter. Configure `STORAGE_BUCKET` and `STORAGE_REGION`; optional `STORAGE_ENDPOINT_URL`, `STORAGE_ACCESS_KEY`, and `STORAGE_SECRET_KEY` support S3-compatible providers. Prefer workload identity/IAM roles over static keys on AWS.

- **AWS S3:** Leave `STORAGE_ENDPOINT_URL` empty (or use an AWS S3 endpoint). Uploads send `ServerSideEncryption="AES256"` (SSE-S3).
- **Cloudflare R2:** Set `STORAGE_ENDPOINT_URL=https://<account_id>.r2.cloudflarestorage.com` and `STORAGE_REGION=auto`. ResumeAI omits the unsupported `ServerSideEncryption="AES256"` header because R2 automatically encrypts stored objects at rest using Cloudflare-managed AES-256 encryption.
- **Tigris:** Set `STORAGE_ENDPOINT_URL=https://t3.storage.dev` (or `https://fly.storage.tigris.dev`) and `STORAGE_REGION=auto`. ResumeAI configures `botocore` with virtual hosted-style addressing (`addressing_style="virtual"`), `request_checksum_calculation="when_required"`, and `response_checksum_validation="when_required"`, and omits `ServerSideEncryption="AES256"` because Tigris automatically encrypts objects at rest using managed keys (and returns `501 NotImplemented` for bucket encryption config APIs).

For every provider, the bucket must remain private with public access blocked, TLS required, least-privilege credentials, access logging, and a lifecycle/backup policy. These bucket/account settings must be verified outside this repository.

Uploads are staged to a private temporary file, signature checked, and copied to the configured private provider. The worker downloads cloud objects to an owner-only temporary file and removes it after parsing. Candidate downloads are authorized by the API and streamed to the caller; no public or signed object URL is generated. Resume deletion removes extracted text and analysis rows and then deletes the object. A cloud delete failure should be treated as an operational incident and reconciled; backup copies are governed by backup retention.

Malware scanning is not implemented. Add a quarantine-and-scan integration before exposing public uploads.

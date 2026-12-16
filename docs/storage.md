# Resume storage

`STORAGE_PROVIDER=local` uses `RESUME_STORAGE_DIR`, which must be outside the frontend public tree and writable only by the service account. Random UUID keys are used instead of browser filenames; files are created with owner-only permissions where supported. Local storage is useful for development and a single host with encrypted persistent disks.

`STORAGE_PROVIDER=s3` uses the optional boto3 adapter. Configure `STORAGE_BUCKET` and `STORAGE_REGION`; optional endpoint and access-key variables support S3-compatible providers. Prefer workload identity/IAM roles over static keys. The adapter uploads with server-side AES256 encryption. The bucket must be private with public access blocked, TLS required, least-privilege IAM, access logging, and a lifecycle/backup policy. These bucket/account settings must be verified outside this repository.

Uploads are staged to a private temporary file, signature checked, and copied to the configured private provider. The worker downloads cloud objects to an owner-only temporary file and removes it after parsing. Candidate downloads are authorized by the API and streamed to the caller; no public or signed object URL is generated. Resume deletion removes extracted text and analysis rows and then deletes the object. A cloud delete failure should be treated as an operational incident and reconciled; backup copies are governed by backup retention.

Malware scanning is not implemented. Add a quarantine-and-scan integration before exposing public uploads.

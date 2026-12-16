# Security review (implementation scope)

This is a practical code review, not an OWASP certification, penetration test, or legal assessment.

## Controls present

- Sensitive APIs require a constant-time comparison of the configured bearer token. Production refuses missing/short tokens, non-PostgreSQL URLs, local HTTP frontend origins, and incomplete S3 configuration.
- Job, application, candidate, resume, batch, and task access is scoped to the configured user/job ownership in the API. Resume downloads check authorization before fetching the private object and stream with `no-store` and `nosniff` headers.
- Uploads allow PDF/DOCX extensions only, check file signatures, apply per-file/count/aggregate size limits, randomize storage keys, and store outside the frontend public tree. The parser applies PDF page and DOCX archive limits.
- SQLAlchemy parameters are used for database operations. Resume storage paths reject traversal. CSV cells are formula-injection safe.
- CORS is restricted to one configured origin. The API adds request IDs, standard browser security headers, a body-size limit, and a per-process request rate limit. Generic server failures return a safe response.
- Logs contain route, status, duration, request ID, and error category; they do not log resume text, credentials, or exception messages.
- S3 objects are uploaded with server-side AES256 encryption and accessed only by server credentials. Downloads remain proxied through the authenticated API; no signed/public URL is returned.
- On 2026-11-07, `pip-audit` reported no known vulnerabilities in installed dependencies and the full `npm audit` reported zero vulnerabilities. The frontend lockfile overrides `minimatch` to patched 11.0.5 only under `@typescript-eslint/typescript-estree`; the older v3 dependency for ESLint plugins remains on its separate compatible branch. `pip-audit` skips the local `resumeai-platform` distribution because it is not published on PyPI; these are dependency advisory scans, not source-code security proofs.

## Findings and unresolved risks

1. **High: one shared bearer credential is not user authentication.** There is no password login, individual session expiry/revocation, MFA, or actual role enforcement. Anyone with the token shares recruiter access. Add an identity provider or individually managed sessions, roles, and tenant boundaries before multi-user or public use.
2. **High: no malware scanning.** Signature and archive checks reduce some abuse but are not antivirus. Quarantine and scan uploaded files before parsing in an internet-facing deployment.
3. **Medium: in-memory rate limiter.** Limits reset on restart and are not shared across replicas. Enforce rate limits at a trusted gateway/WAF for a multi-instance service.
4. **Medium: worker timeout cannot interrupt a stuck parser.** Expired tasks become retryable after restart/poll; hard CPU/memory/time isolation requires a container or process supervisor policy.
5. **Medium: deletion cannot erase historical backups.** Backup expiry, encryption, access control, and restore-time deletion reconciliation need operational policy.
6. **Medium: S3 bucket policy is external configuration.** The app cannot prove the bucket blocks public access or that IAM is least-privileged. Verify these at the cloud account level.
7. **Low/Medium: no CSP, CSRF, or cookie controls.** The current dashboard uses a bearer token held in tab memory and sends authorization headers, not cookies, so CSRF does not apply to this mechanism. Review XSS/CSP and authentication changes before introducing cookies or untrusted script sources.
8. **Deployment exposure depends on infrastructure.** Compose binds local ports only and has no TLS proxy. A hosted environment must configure TLS, network policy, trusted proxy headers, and secrets externally.
9. **Medium: Starlette is a pre-release line.** The dependency audit's first patched release line for current advisories is Starlette 1.x. The app is pinned to 1.10.0 and its 29-test suite passes, but upstream marks this line Alpha; re-evaluate the pin as stable releases arrive and run the regression suite before upgrading.

The matching output remains a baseline, not a hiring prediction. Security controls do not validate fairness or suitability for employment decisions.

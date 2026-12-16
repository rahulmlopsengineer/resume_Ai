# Synthetic local performance smoke test

Run from the repository root after installing dev dependencies:

```powershell
cd backend
python -m app.evaluation.deployment_benchmark
```

The harness creates an in-memory SQLite database and synthetic PDF resumes in temporary storage. It measures a 10-resume upload batch, 10 real worker parse/persist cycles, repeated PDF parsing, one matching run, one authorized file download, and 80 concurrent liveness requests. It does not read or write the project SQLite database or use real applicant records.

One post-security-upgrade run on Windows, Python 3.13.3, FastAPI 0.162.0, Starlette 1.10.0, pypdf 6.21.4, and scikit-learn 1.6.1 produced:

| Operation | Measurement |
|---|---:|
| 10-file upload batch | 416 ms |
| Worker parse and persist | median 30 ms; p95 58 ms; 31 tasks/s |
| PDF parser only | median 8.6 ms; p95 12.9 ms |
| Matching run over 10 resumes | 103 ms |
| Authorized file download | 33 ms |
| 80 concurrent `/health` requests (8 clients) | 1,275 ms wall time; median 119 ms; p95 157 ms |
| Peak traced Python allocations | 4.4 MB |

These are one-machine smoke measurements with tiny generated PDFs, Windows filesystem and TestClient overhead, and a single process. Tracemalloc does not capture all native-library memory. They are not representative capacity numbers, cloud latency, or a service-level objective. The project has not been load-tested against PostgreSQL/S3 or large files. The worker and DB-backed queue are appropriate for this initial scale; larger matching workloads and multi-instance rate limits need an external load test and gateway monitoring.

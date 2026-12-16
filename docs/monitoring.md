# Monitoring and logs

- `GET /health` is a liveness check and does not depend on external services.
- `GET /ready` performs `SELECT 1` and checks the configured storage provider; it returns 503 when either dependency is unavailable.
- Existing `GET /api/v1/health` is retained for compatibility.
- API logs include timestamp from the logging runtime, request ID, method, path, status, and duration. Worker logs include task identifiers and failure categories. Resume contents, filenames, tokens, and exception text are excluded.
- Responses include `X-Request-ID`; forward this identifier to support logs without sharing applicant data.

The project does not currently export metrics or send logs to an external system. A hosting platform can collect stdout/stderr. Add OpenTelemetry or provider-native dashboards for request latency/error rate, task age/count by status, retry/failure count, database readiness, storage failures, and worker liveness. Configure retention and access control on the log platform. Do not attach request bodies or resume text to traces.

The worker has a container healthcheck and task lease recovery, but no independent heartbeat service. Monitor queued task age and stale-task error codes in the database/logs.

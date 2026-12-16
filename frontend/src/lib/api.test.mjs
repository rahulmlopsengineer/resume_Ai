import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { apiRequest, isApiPage, isDashboardSummary, normalizeApiBase } from "./api.ts";

const originalFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = originalFetch;
});

test("apiRequest sends bearer auth, JSON headers, and disables caching", async () => {
  let request;
  globalThis.fetch = async (input, init) => {
    request = { url: String(input), init };
    return Response.json({ ok: true });
  };

  const result = await apiRequest("http://api.local/api/v1/", "synthetic-token", "/jobs", {
    method: "POST",
    body: JSON.stringify({ title: "Synthetic role" }),
  });

  assert.deepEqual(result, { ok: true });
  assert.equal(request?.url, "http://api.local/api/v1/jobs");
  const headers = new Headers(request?.init?.headers);
  assert.equal(headers.get("Authorization"), "Bearer synthetic-token");
  assert.equal(headers.get("Content-Type"), "application/json");
  assert.equal(request?.init?.cache, "no-store");
});

test("normalizeApiBase adds the backend API prefix and strips Swagger docs", () => {
  assert.equal(normalizeApiBase("http://127.0.0.1:8000"), "http://127.0.0.1:8000/api/v1");
  assert.equal(normalizeApiBase("http://127.0.0.1:8000/docs#/"), "http://127.0.0.1:8000/api/v1");
  assert.equal(normalizeApiBase("http://api.local/api/v1/"), "http://api.local/api/v1");
});

test("apiRequest reports the actual API route when a server returns a generic 404", async () => {
  let requestedUrl = "";
  globalThis.fetch = async input => {
    requestedUrl = String(input);
    return new Response("Not Found", { status: 404 });
  };
  await assert.rejects(
    apiRequest("http://127.0.0.1:8000", "synthetic-token", "/models/health"),
    /API endpoint not found.*http:\/\/127\.0\.0\.1:8000\/api\/v1\/models\/health.*FastAPI server/i,
  );
  assert.equal(requestedUrl, "http://127.0.0.1:8000/api/v1/models/health");
});

test("apiRequest rejects responses that fail the supplied shape check", async () => {
  globalThis.fetch = async () => Response.json({ unexpected: true });
  await assert.rejects(
    apiRequest("http://api.local", "synthetic-token", "/dashboard/summary", {}, isDashboardSummary),
    /unexpected format/,
  );
});

test("apiRequest turns unauthorized responses into a reconnect message", async () => {
  globalThis.fetch = async () => Response.json({ detail: "Unauthorized" }, { status: 401 });
  await assert.rejects(
    apiRequest("http://api.local", "synthetic-token", "/dashboard/summary"),
    /token is invalid/i,
  );
});

test("dashboard and paginated response validators accept API-shaped data", () => {
  const summary = {
    jobs: 1,
    batches: 2,
    candidates: 3,
    processed_resumes: 2,
    awaiting_processing: 1,
    failed_tasks: 0,
    awaiting_review: 3,
    shortlisted: 0,
    recent_activity: [],
  };
  assert.equal(isDashboardSummary(summary), true);
  assert.equal(isApiPage({ items: [{ id: "job-1" }], total: 1, limit: 10, offset: 0 }, value => typeof value === "object" && value !== null && "id" in value), true);
  assert.equal(isApiPage({ items: [null], total: 1, limit: 10, offset: 0 }, value => typeof value === "string"), false);
});

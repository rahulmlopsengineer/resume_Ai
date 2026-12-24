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

import { compatibilityMeta, fetchProviders, formatBytes, saveGroqConfig } from "./ai-models.ts";
import { normalizeCompanionUrl, pairCompanion, streamCompanionDownloadEvents } from "./companion.ts";

test("normalizeCompanionUrl restricts companion connections to localhost HTTP", () => {
  assert.equal(normalizeCompanionUrl(""), "http://127.0.0.1:43110");
  assert.equal(normalizeCompanionUrl("http://localhost:43110/"), "http://localhost:43110");
  assert.throws(() => normalizeCompanionUrl("http://192.168.1.50:43110"), /127\.0\.0\.1 or http:\/\/localhost/i);
  assert.throws(() => normalizeCompanionUrl("https://evil.example"), /127\.0\.0\.1 or http:\/\/localhost/i);
});

test("companion pairing and SSE download stream parser handle real progress events", async () => {
  globalThis.fetch = async (input, init) => {
    const url = String(input);
    if (url.endsWith("/api/v1/local/pair")) {
      assert.equal(init?.method, "POST");
      return Response.json({ token: "comp-token", companion_id: "abc", paired_at: "2026-12-17T00:00:00Z" });
    }
    const encoder = new TextEncoder();
    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(encoder.encode('data: {"type":"progress","download":{"download_id":"d1","model_id":"gemma3:1b","ollama_tag":"gemma3:1b","status":"Downloading","progress_percent":50,"downloaded_bytes":50,"total_bytes":100,"speed_bytes_per_second":10,"message":"downloading","error_message":null,"started_at":"2026-12-17T00:00:00Z","updated_at":"2026-12-17T00:00:01Z","completed_at":null}}\n\n'));
        controller.enqueue(encoder.encode('data: {"type":"done","download":{"download_id":"d1","model_id":"gemma3:1b","ollama_tag":"gemma3:1b","status":"Installed","progress_percent":100,"downloaded_bytes":100,"total_bytes":100,"speed_bytes_per_second":10,"message":"Installed","error_message":null,"started_at":"2026-12-17T00:00:00Z","updated_at":"2026-12-17T00:00:02Z","completed_at":"2026-12-17T00:00:02Z"}}\n\n'));
        controller.close();
      },
    });
    return new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } });
  };

  const paired = await pairCompanion("http://127.0.0.1:43110", "123456");
  assert.equal(paired.token, "comp-token");

  const seen = [];
  await streamCompanionDownloadEvents("http://127.0.0.1:43110", paired.token, "d1", (evt) => {
    seen.push(evt.download?.status);
  });
  assert.deepEqual(seen, ["Downloading", "Installed"]);
});

test("ai-models client calls provider endpoints and formats compatibility metadata", async () => {
  let lastRequest;
  globalThis.fetch = async (input, init) => {
    lastRequest = { url: String(input), method: init?.method || "GET", body: init?.body };
    return Response.json({ active_provider: "demo", active_model: "resumeai:deterministic-demo", deployment_mode: "local", providers: [] });
  };
  const list = await fetchProviders("http://127.0.0.1:8000", "tok");
  assert.equal(list.active_provider, "demo");
  assert.equal(lastRequest?.url, "http://127.0.0.1:8000/api/v1/ai/providers");

  await saveGroqConfig("http://127.0.0.1:8000", "tok", { selected_model: "llama-3.3-70b-versatile" });
  assert.equal(lastRequest?.method, "PUT");
  assert.equal(lastRequest?.url, "http://127.0.0.1:8000/api/v1/ai/providers/groq/config");

  assert.equal(formatBytes(1_500_000_000), "1.5 GB");
  assert.equal(compatibilityMeta("compatible").tone, "green");
  assert.equal(compatibilityMeta("not_recommended").tone, "red");
  assert.equal(compatibilityMeta("insufficient_information").tone, "gray");
});

export type DashboardSummary = {
  jobs: number;
  batches: number;
  candidates: number;
  processed_resumes: number;
  awaiting_processing: number;
  failed_tasks: number;
  awaiting_review: number;
  shortlisted: number;
  recent_activity: Array<{ event_id: string; action: string; details: Record<string, unknown>; created_at: string }>;
};

export type ApiPage<T> = { items: T[]; total: number; limit: number; offset: number };
export type JobListItem = { id: string; title: string; description: string; created_at: string; requirements_count: number; batch_count: number; candidate_count: number; latest_run_id: string | null };

type Validator<T> = (value: unknown) => value is T;

export function normalizeApiBase(value: string): string {
  const base = value.trim().replace(/\/+$/, "").replace(/\/docs(?:[#?].*)?$/i, "");
  if (!base) return "http://127.0.0.1:8000/api/v1";
  return /\/api\/v1$/i.test(base) ? base : `${base}/api/v1`;
}

export async function apiRequest<T>(base: string, token: string, path: string, init: RequestInit = {}, validate?: Validator<T>): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (init.body && typeof init.body === "string" && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const requestUrl = `${normalizeApiBase(base)}${path}`;
  const response = await fetch(requestUrl, { ...init, headers, cache: "no-store" });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      message = typeof body.detail === "string" ? body.detail : body.detail?.message || message;
    } catch { /* Keep the safe status message when the API did not return JSON. */ }
    if (response.status === 401) message = "Your API session expired or the token is invalid. Reconnect in Settings or sign in again.";
    if (response.status === 404 && /^(?:not found|request failed \(404\))$/i.test(message.trim())) {
      const url = new URL(requestUrl);
      message = `API endpoint not found: ${init.method || "GET"} ${url.origin}${url.pathname}. Use the FastAPI server at http://127.0.0.1:8000/api/v1 (or check the backend route prefix).`;
    }
    throw new Error(message);
  }
  const data: unknown = await response.json();
  if (validate && !validate(data)) throw new Error("The API returned data in an unexpected format.");
  return data as T;
}

export async function apiBlob(base: string, token: string, path: string): Promise<Blob> {
  const requestUrl = `${normalizeApiBase(base)}${path}`;
  const response = await fetch(requestUrl, { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try { const body = await response.json(); message = body.detail?.message || body.detail || message; } catch { /* Keep status fallback. */ }
    if (response.status === 401) message = "Your API session expired or the token is invalid. Sign in again.";
    if (response.status === 404 && /^(?:not found|request failed \(404\))$/i.test(String(message).trim())) message = `API endpoint not found: GET ${new URL(requestUrl).pathname}. Check that the backend is running and the API base ends with /api/v1.`;
    throw new Error(message);
  }
  return response.blob();
}

export function isDashboardSummary(value: unknown): value is DashboardSummary {
  if (!isRecord(value)) return false;
  const numeric = ["jobs", "batches", "candidates", "processed_resumes", "awaiting_processing", "failed_tasks", "awaiting_review", "shortlisted"];
  return numeric.every(key => typeof value[key] === "number") && Array.isArray(value.recent_activity);
}

export function isApiPage<T>(value: unknown, itemCheck: Validator<T>): value is ApiPage<T> {
  return isRecord(value) && Array.isArray(value.items) && value.items.every(itemCheck) && typeof value.total === "number" && typeof value.limit === "number" && typeof value.offset === "number";
}

export function isJobListItem(value: unknown): value is JobListItem {
  return isRecord(value) && typeof value.id === "string" && typeof value.title === "string" && typeof value.description === "string" && typeof value.created_at === "string" && typeof value.requirements_count === "number" && typeof value.batch_count === "number" && typeof value.candidate_count === "number";
}

export function isCreatedJob(value: unknown): value is { id: string } {
  return isRecord(value) && typeof value.id === "string";
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

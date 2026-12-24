function normalizeBaseUrl(value: string): string {
  const base = value.trim().replace(/\/+$/, "").replace(/\/docs(?:[#?].*)?$/i, "");
  if (!base) return "http://127.0.0.1:8000/api/v1";
  return /\/api\/v1$/i.test(base) ? base : `${base}/api/v1`;
}

async function aiApiRequest<T>(base: string, token: string, path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (init.body && typeof init.body === "string" && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(`${normalizeBaseUrl(base)}${path}`, { ...init, headers, cache: "no-store" });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      message = typeof body.detail === "string" ? body.detail : body.detail?.message || message;
    } catch {
      /* keep status fallback */
    }
    if (response.status === 401) message = "Your API session expired or the token is invalid. Reconnect in Settings or sign in again.";
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export type AIProviderSummary = {
  provider_id: "groq" | "ollama" | "demo";
  display_name: string;
  status: string;
  configured: boolean;
  is_active: boolean;
  is_cloud: boolean;
  selected_model: string | null;
  available_models: string[];
  message: string;
  error_code: string | null;
  actionable_hint: string | null;
  api_key_configured: boolean;
  api_key_masked: string | null;
  base_url: string | null;
  preferences: Record<string, unknown>;
  last_tested_at: string | null;
  last_test_status: string | null;
  last_test_error: string | null;
  extra: Record<string, unknown>;
};

export type ProvidersListResponse = {
  active_provider: "groq" | "ollama" | "demo";
  active_model: string;
  deployment_mode: "local" | "cloud";
  providers: AIProviderSummary[];
};

export type ActiveProviderSummary = {
  provider_id: "groq" | "ollama" | "demo";
  provider_label: string;
  model_id: string | null;
  is_cloud: boolean;
  configured: boolean;
  deployment_mode: "local" | "cloud";
};

export type UnifiedModelEntry = {
  model_id: string;
  remote_model_id?: string | null;
  name: string;
  provider: string;
  provider_id?: string;
  family?: string | null;
  parameter_count?: string | null;
  quantization?: string | null;
  category: string;
  version: string;
  size_bytes: number | null;
  installed_size_bytes: number | null;
  size_source: string;
  purpose: string;
  architecture: string;
  supported_tasks: string[];
  context_length: number | null;
  context_source: string;
  license: string;
  license_url: string | null;
  documentation_url: string | null;
  install_method: string;
  ollama_tag: string | null;
  installed: boolean;
  features: string[];
  active_features: string[];
  minimum_ram_bytes: number | null;
  recommended_ram_bytes: number | null;
  minimum_vram_bytes: number | null;
  requirements_confidence: string;
  hardware_compatibility: string;
  hardware_reason: string;
  compatibility_status?: string;
  disk_compatibility?: string;
  disk_reason?: string;
  is_cloud?: boolean;
  is_active_model?: boolean;
};

export function fetchProviders(base: string, token: string): Promise<ProvidersListResponse> {
  return aiApiRequest(base, token, "/ai/providers");
}

export function fetchActiveProvider(base: string, token: string): Promise<ActiveProviderSummary> {
  return aiApiRequest(base, token, "/ai/providers/active");
}

export function activateAIProvider(
  base: string,
  token: string,
  payload: { provider_id: "groq" | "ollama" | "demo"; model_id?: string; verify_availability?: boolean; companion_verified?: boolean },
): Promise<ActiveProviderSummary> {
  return aiApiRequest(base, token, "/ai/providers/active", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function saveGroqConfig(
  base: string,
  token: string,
  payload: { api_key?: string; selected_model?: string; base_url?: string; timeout_seconds?: number },
): Promise<{
  provider_id: string;
  configured: boolean;
  api_key_configured: boolean;
  api_key_masked: string | null;
  selected_model: string | null;
  base_url: string;
}> {
  return aiApiRequest(base, token, "/ai/providers/groq/config", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function testGroqConnection(
  base: string,
  token: string,
  payload: { api_key?: string; selected_model?: string; base_url?: string } = {},
): Promise<{
  provider_id: string;
  connected: boolean;
  status: string;
  selected_model: string;
  available_models: string[];
  message: string;
  error_code: string | null;
  actionable_hint: string | null;
}> {
  return aiApiRequest(base, token, "/ai/providers/groq/test", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteGroqConfig(base: string, token: string): Promise<{ removed: boolean; active_provider: string | null }> {
  return aiApiRequest(base, token, "/ai/providers/groq/config", { method: "DELETE" });
}

export function fetchUnifiedCatalog(
  base: string,
  token: string,
  params: { q?: string; provider?: string; family?: string; category?: string; compatibility?: string } = {},
): Promise<{ items: UnifiedModelEntry[]; count: number; deployment_mode: string }> {
  const qs = new URLSearchParams();
  if (params.q) qs.set("q", params.q);
  if (params.provider && params.provider !== "all") qs.set("provider", params.provider);
  if (params.family && params.family !== "all") qs.set("family", params.family);
  if (params.category && params.category !== "all") qs.set("category", params.category);
  if (params.compatibility && params.compatibility !== "all") qs.set("compatibility", params.compatibility);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return aiApiRequest(base, token, `/ai/models/catalog${suffix}`);
}

export function runAIInference(
  base: string,
  token: string,
  payload: { prompt: string; provider_id?: "groq" | "ollama" | "demo"; model_id?: string; temperature?: number; timeout_seconds?: number },
): Promise<{ provider_id: string; provider_label: string; model_id: string; content: string; is_cloud: boolean; duration_ms: number }> {
  return aiApiRequest(base, token, "/ai/inference/generate", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function formatBytes(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "Unavailable";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let amount = value;
  let unit = 0;
  while (amount >= 1000 && unit < units.length - 1) {
    amount /= 1000;
    unit++;
  }
  return `${amount.toFixed(unit ? 1 : 0)} ${units[unit]}`;
}

export function compatibilityMeta(status: string | undefined): { label: string; tone: "green" | "amber" | "red" | "gray" } {
  switch (status) {
    case "compatible":
      return { label: "Compatible", tone: "green" };
    case "compatible_with_limitations":
    case "cpu_recommended":
      return { label: "Compatible with limitations", tone: "amber" };
    case "not_recommended":
    case "insufficient_ram":
    case "insufficient_disk":
    case "insufficient_resources":
    case "unsupported_runtime":
      return { label: "Not recommended", tone: "red" };
    default:
      return { label: "Insufficient information", tone: "gray" };
  }
}

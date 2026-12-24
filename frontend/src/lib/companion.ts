export type CompanionStatus = {
  companion_status: string;
  companion_id: string;
  companion_version: string;
  bind_host: string;
  port: number;
  ollama_installed: boolean;
  ollama_status: string;
  ollama_version: string | null;
  installed_model_count: number;
  active_model: string | null;
  requires_pairing: boolean;
};

export type CompanionHardware = {
  os_name: string;
  os_release: string;
  os_version: string;
  architecture: string;
  cpu_name: string | null;
  cpu_cores: number | null;
  cpu_usage_percent: number | null;
  ram_total_bytes: number | null;
  ram_available_bytes: number | null;
  disk_total_bytes: number | null;
  disk_available_bytes: number | null;
  ollama_model_store_available_bytes: number | null;
  gpu_name: string | null;
  gpu_driver_version: string | null;
  cuda_version: string | null;
  vram_total_bytes: number | null;
  vram_used_bytes: number | null;
  vram_available_bytes: number | null;
  gpu_usage_percent: number | null;
  ollama_status: string;
  ollama_version: string | null;
  detected_vs_estimated_note?: string;
};

export type CompanionInstalledModel = {
  model_id: string;
  name: string;
  size_bytes: number | null;
  family: string | null;
  parameter_count: string | null;
  quantization: string | null;
  runtime: string;
  status: string;
  active: boolean;
  last_used_at: string | null;
  modified_at: string | null;
  digest: string | null;
};

export type CompanionDownload = {
  download_id: string;
  model_id: string;
  ollama_tag: string;
  status: "Not Started" | "Queued" | "Downloading" | "Verifying" | "Installed" | "Failed" | "Cancelled" | string;
  progress_percent: number | null;
  downloaded_bytes: number | null;
  total_bytes: number | null;
  speed_bytes_per_second: number | null;
  message: string;
  error_message: string | null;
  started_at: string;
  updated_at: string;
  completed_at: string | null;
};

export const DEFAULT_COMPANION_URL = "http://127.0.0.1:43110";

export function normalizeCompanionUrl(value: string): string {
  const trimmed = value.trim().replace(/\/+$/, "");
  if (!trimmed) return DEFAULT_COMPANION_URL;
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new Error("Companion URL must be a valid http://127.0.0.1:<port> or http://localhost:<port> address.");
  }
  if (parsed.protocol !== "http:" || !["127.0.0.1", "localhost"].includes(parsed.hostname)) {
    throw new Error("For security, the Local Companion URL must use http://127.0.0.1 or http://localhost.");
  }
  return `${parsed.protocol}//${parsed.host}`;
}

async function companionRequest<T>(
  baseUrl: string,
  path: string,
  token?: string,
  init: RequestInit = {},
): Promise<T> {
  const normalized = normalizeCompanionUrl(baseUrl);
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && typeof init.body === "string" && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  let response: Response;
  try {
    response = await fetch(`${normalized}${path}`, { ...init, headers, cache: "no-store" });
  } catch {
    throw new Error(
      `Cannot reach Local Companion at ${normalized}. Start local-companion on Windows and allow this browser origin if using HTTPS.`,
    );
  }
  if (!response.ok) {
    let message = `Local Companion error (${response.status})`;
    try {
      const body = await response.json();
      message = body.detail?.message || body.detail || message;
    } catch {
      /* keep status fallback */
    }
    throw new Error(String(message));
  }
  return (await response.json()) as T;
}

export function getCompanionStatus(baseUrl: string): Promise<CompanionStatus> {
  return companionRequest<CompanionStatus>(baseUrl, "/api/v1/local/status");
}

export function pairCompanion(
  baseUrl: string,
  pairingCode: string,
): Promise<{ token: string; companion_id: string; paired_at: string }> {
  return companionRequest(baseUrl, "/api/v1/local/pair", undefined, {
    method: "POST",
    body: JSON.stringify({ pairing_code: pairingCode.trim() }),
  });
}

export function getCompanionHardware(baseUrl: string, token: string): Promise<CompanionHardware> {
  return companionRequest(baseUrl, "/api/v1/local/hardware", token);
}

export function getCompanionModels(
  baseUrl: string,
  token: string,
): Promise<{ ollama_status: string; ollama_version: string | null; active_model: string | null; items: CompanionInstalledModel[]; count: number }> {
  return companionRequest(baseUrl, "/api/v1/local/models", token);
}

export function getCompanionCatalog(
  baseUrl: string,
  token: string,
): Promise<{ items: Array<Record<string, unknown>>; count: number; ollama_status: string }> {
  return companionRequest(baseUrl, "/api/v1/local/catalog", token);
}

export function startCompanionDownload(
  baseUrl: string,
  token: string,
  modelId: string,
): Promise<CompanionDownload> {
  return companionRequest(baseUrl, "/api/v1/local/models/pull", token, {
    method: "POST",
    body: JSON.stringify({ model_id: modelId, confirmed: true }),
  });
}

export function getCompanionDownloads(
  baseUrl: string,
  token: string,
): Promise<{ items: CompanionDownload[] }> {
  return companionRequest(baseUrl, "/api/v1/local/downloads", token);
}

export function cancelCompanionDownload(
  baseUrl: string,
  token: string,
  downloadId: string,
): Promise<CompanionDownload> {
  return companionRequest(baseUrl, `/api/v1/local/downloads/${encodeURIComponent(downloadId)}/cancel`, token, {
    method: "POST",
  });
}

export function activateCompanionModel(
  baseUrl: string,
  token: string,
  modelId: string,
): Promise<{ active_model: string; activated: boolean }> {
  return companionRequest(baseUrl, `/api/v1/local/models/${encodeURIComponent(modelId)}/activate`, token, {
    method: "POST",
  });
}

export function deleteCompanionModel(
  baseUrl: string,
  token: string,
  modelId: string,
): Promise<{ model_id: string; deleted: boolean }> {
  return companionRequest(baseUrl, `/api/v1/local/models/${encodeURIComponent(modelId)}`, token, {
    method: "DELETE",
  });
}

export function runCompanionInference(
  baseUrl: string,
  token: string,
  body: { model_id?: string; prompt?: string; messages?: Array<{ role: string; content: string }>; temperature?: number; timeout_seconds?: number },
): Promise<{ model_id: string; content: string; duration_ms: number; prompt_tokens?: number | null; generated_tokens?: number | null }> {
  return companionRequest(baseUrl, "/api/v1/local/inference", token, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function streamCompanionDownloadEvents(
  baseUrl: string,
  token: string,
  downloadId: string,
  onEvent: (event: { type: string; download?: CompanionDownload; message?: string }) => void,
  signal?: AbortSignal,
): Promise<void> {
  const normalized = normalizeCompanionUrl(baseUrl);
  const response = await fetch(
    `${normalized}/api/v1/local/downloads/${encodeURIComponent(downloadId)}/events`,
    {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
      signal,
    },
  );
  if (!response.ok || !response.body) {
    throw new Error(`Could not subscribe to download events (${response.status}).`);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";
    for (const part of parts) {
      const line = part
        .split("\n")
        .find((row) => row.startsWith("data: "));
      if (!line) continue;
      try {
        const parsed = JSON.parse(line.slice(6)) as { type: string; download?: CompanionDownload; message?: string };
        onEvent(parsed);
      } catch {
        /* ignore malformed chunk */
      }
    }
  }
}

/* eslint-disable react-hooks/set-state-in-effect */
"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Badge, PageHeader, useAuth } from "../components";
import { apiRequest } from "@/lib/api";

type Model = {
  model_id: string; name: string; provider: string; category: string; version: string;
  size_bytes: number | null; installed_size_bytes: number | null; size_source: string;
  purpose: string; architecture: string; quantization?: string | null; supported_tasks: string[]; context_length: number | null;
  recommendation_status: string;
  context_source: string; license: string; license_url: string | null; documentation_url: string | null;
  install_method: string; installed: boolean; features: string[]; active_features: string[];
  minimum_ram_bytes: number | null; recommended_ram_bytes: number | null; minimum_vram_bytes: number | null;
  requirements_confidence: string; hardware_compatibility: string; hardware_reason: string;
  compatibility_status?: string;
  disk_compatibility?: string; disk_reason?: string;
  ollama_service_status?: string;
  downloaded_locally?: boolean; verified?: boolean; tested?: boolean; loaded?: boolean | null;
  loaded_status?: string; test_status?: Record<string, string>;
};
type Hardware = {
  cpu_name: string | null; cpu_cores: number | null; cpu_usage_percent: number | null; python_version: string | null;
  ram_total_bytes: number | null; ram_available_bytes: number | null; gpu_name: string | null;
  gpu_driver_version: string | null; cuda_version: string | null; nvidia_smi_available: boolean;
  vram_total_bytes: number | null; vram_used_bytes: number | null; vram_available_bytes: number | null; cuda_runtime_status: string; gpu_usage_percent: number | null;
  disk_total_bytes: number | null; disk_available_bytes: number | null; ollama_model_store_available_bytes: number | null; ollama_status: string;
  ollama_version: string | null;
};
type InstallTask = {
  task_id: string; model_id: string; status: string; progress_percent: number | null;
  downloaded_bytes: number | null; total_bytes: number | null; speed_bytes_per_second: number | null;
  message: string; error_message: string | null; created_at: string; updated_at: string; completed_at: string | null; estimated_remaining_seconds?: number | null; stage?: string;
};
type ActiveModel = { feature: string; model_id: string; enabled: boolean; configuration: { context_length?: number; temperature?: number; timeout_seconds?: number; keep_alive_seconds?: number; max_concurrent_requests?: number; execution_mode?: string }; updated_at: string | null };
type TestRun = { test_run_id: string; model_id: string; feature: string; status: string; execution_duration_ms: number | null; output_valid: boolean | null; error_message: string | null; tested_at: string };
type Recommendation = { model_id: string; status: string; reason: string };
type Tab = "overview" | "library" | "active" | "downloads" | "performance" | "playground" | "settings" | "ocr";
const RUNNING_INSTALL_STATUSES = ["waiting", "downloading", "installing", "verifying", "cancelling", "removing"];
const TABS: Array<{ id: Tab; label: string }> = [
  { id: "overview", label: "Overview" }, { id: "library", label: "Model library" },
  { id: "active", label: "Active models" }, { id: "downloads", label: "Downloads" },
  { id: "performance", label: "Performance" }, { id: "playground", label: "Playground" }, { id: "settings", label: "Settings" },
  { id: "ocr", label: "OCR management" },
];

type OCRState = { model_id: string; model_name: string; model_version: string | null; installed: boolean; verified: boolean; storage_path: string; package_installed: boolean; liteparse_version: string | null; status: string };
type OCRJob = { task_id: string; resume_id: string; status: string; ocr_status: string; ocr_pages: number; page_count: number; error_code: string | null; updated_at: string | null };
type OCRTestResult = { task_id: string; status: string; error_code: string | null; error_message: string | null; extraction_status: string | null; page_data: Array<{ page_number: number; text: string; extraction_provider?: string; model_version?: string | null; start_offset?: number; end_offset?: number }>; extraction_metadata: Record<string, unknown> };

export default function ModelManagementPage() {
  const { base, token } = useAuth();
  const [models, setModels] = useState<Model[]>([]);
  const [hardware, setHardware] = useState<Hardware | null>(null);
  const [health, setHealth] = useState<Record<string, unknown> | null>(null);
  const [runtime, setRuntime] = useState<Record<string, unknown> | null>(null);
  const [active, setActive] = useState<ActiveModel[]>([]);
  const [tasks, setTasks] = useState<InstallTask[] | null>(null);
  const [tests, setTests] = useState<TestRun[]>([]);
  const [recommendations, setRecommendations] = useState<Recommendation[]>([]);
  const [tab, setTab] = useState<Tab>("overview");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [compatibilityFilter, setCompatibilityFilter] = useState("all");
  const [selectedModel, setSelectedModel] = useState<Model | null>(null);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [feature, setFeature] = useState("recruiter_chat");
  const [adminDraft, setAdminDraft] = useState("");
  const [adminToken, setAdminToken] = useState("");
  const [configurationModel, setConfigurationModel] = useState("");
  const [contextLength, setContextLength] = useState(2048);
  const [temperature, setTemperature] = useState(0);
  const [timeoutSeconds, setTimeoutSeconds] = useState(180);
  const [keepAliveSeconds, setKeepAliveSeconds] = useState(300);
  const [maxConcurrent, setMaxConcurrent] = useState(1);
  const [executionMode, setExecutionMode] = useState("auto");
  const [semanticThreshold, setSemanticThreshold] = useState(0.72);
  const [playgroundModel, setPlaygroundModel] = useState("");
  const [playgroundPrompt, setPlaygroundPrompt] = useState("Summarize the requirements for a recruiter in plain language.");
  const [playgroundTimeout, setPlaygroundTimeout] = useState(180);
  const [playgroundResponse, setPlaygroundResponse] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [ocr, setOcr] = useState<OCRState | null>(null);
  const [ocrHealth, setOcrHealth] = useState<Record<string, unknown> | null>(null);
  const [ocrProvider, setOcrProvider] = useState("legacy");
  const [ocrJobs, setOcrJobs] = useState<OCRJob[]>([]);
  const [ocrTestResumeId, setOcrTestResumeId] = useState("");
  const [ocrTestTaskId, setOcrTestTaskId] = useState("");
  const [ocrTestResult, setOcrTestResult] = useState<OCRTestResult | null>(null);

  const runPlayground = async () => { setBusy(true); setError(""); setPlaygroundResponse(null); try { const response=await apiRequest<Record<string,unknown>>(base,token,"/llm/generate",{method:"POST",body:JSON.stringify({model_id:playgroundModel,prompt:playgroundPrompt,temperature,context_length:contextLength,timeout_seconds:playgroundTimeout})}); setPlaygroundResponse(response); } catch(cause) { setError(messageOf(cause)); } finally { setBusy(false); } };

  const refresh = useCallback(async () => {
    setError("");
    try {
      const [modelResult, hardwareResult, healthResult, activeResult, performanceResult, recommendationResult, runtimeResult, ocrResult, ocrHealthResult, ocrProviderResult, ocrJobsResult] = await Promise.all([
        apiRequest<{ items: Model[] }>(base, token, "/models"),
        apiRequest<Hardware>(base, token, "/models/hardware"),
        apiRequest<Record<string, unknown>>(base, token, "/models/health"),
        apiRequest<{ items: ActiveModel[] }>(base, token, "/models/active"),
        apiRequest<{ items: TestRun[] }>(base, token, "/models/performance"),
        apiRequest<{ items: Recommendation[] }>(base, token, "/models/recommendations"),
        apiRequest<Record<string, unknown>>(base, token, "/models/resources"),
        apiRequest<OCRState>(base, token, "/ocr/models/status"),
        apiRequest<Record<string, unknown>>(base, token, "/ocr/health"),
        apiRequest<{ selected_provider: string }>(base, token, "/ocr/providers"),
        apiRequest<{ items: OCRJob[] }>(base, token, "/ocr/jobs"),
      ]);
      setModels(modelResult.items); setHardware(hardwareResult); setHealth(healthResult); setRuntime(runtimeResult);
      setActive(activeResult.items); setTests(performanceResult.items);
      setRecommendations(recommendationResult.items);
      setOcr(ocrResult); setOcrHealth(ocrHealthResult); setOcrProvider(ocrProviderResult.selected_provider); setOcrJobs(ocrJobsResult.items);
      setSelectedModel((current) => current ? modelResult.items.find((item) => item.model_id === current.model_id) || null : null);
    } catch (cause) { setError(messageOf(cause)); }
  }, [base, token]);

  useEffect(() => {
    if (!ocrTestTaskId) return;
    let live = true;
    const poll = async () => {
      try {
        const result = await apiRequest<OCRTestResult>(base, token, `/ocr/test/${encodeURIComponent(ocrTestTaskId)}`);
        if (live) {
          setOcrTestResult(result);
          if (["completed", "failed"].includes(result.status)) {
            window.clearInterval(timer);
            await refresh();
          }
        }
      } catch (cause) { if (live) setError(messageOf(cause)); }
    };
    const timer = window.setInterval(() => { void poll(); }, 2500);
    void poll();
    return () => { live = false; window.clearInterval(timer); };
  }, [base, token, ocrTestTaskId, refresh]);

  const loadTasks = useCallback(async (secret: string) => {
    const response = await modelAdminRequest<{ items: InstallTask[] }>(base, token, secret, "/models/install-tasks");
    setTasks(response.items);
  }, [base, token]);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    const configuration = active.find((item) => item.feature === feature && item.model_id === configurationModel)?.configuration;
    if (configuration) {
      setContextLength(configuration.context_length || 4096); setTemperature(configuration.temperature || 0);
      setTimeoutSeconds(configuration.timeout_seconds || 180); setKeepAliveSeconds(configuration.keep_alive_seconds ?? 300); setMaxConcurrent(configuration.max_concurrent_requests ?? 1); setExecutionMode(configuration.execution_mode || "auto");
    }
  }, [active, feature, configurationModel]);
  useEffect(() => {
    if (!adminToken) return;
    let live = true;
    const poll = () => { void loadTasks(adminToken).catch((cause) => { if (live) setError(messageOf(cause)); }); };
    poll();
    const timer = window.setInterval(poll, 2000);
    return () => { live = false; window.clearInterval(timer); };
  }, [adminToken, loadTasks]);

  const filteredModels = useMemo(() => models.filter((model) => {
    const text = `${model.name} ${model.provider} ${model.category} ${model.purpose} ${model.supported_tasks.join(" ")}`.toLowerCase();
    return (!search || text.includes(search.toLowerCase()))
      && (category === "all" || model.category === category)
      && (statusFilter === "all" || (statusFilter === "installed" ? model.installed : !model.installed))
      && (compatibilityFilter === "all" || (compatibilityFilter === "compatible" ? ["compatible", "compatible_with_limitations", "cpu_recommended"].includes(model.compatibility_status || model.hardware_compatibility) : !["compatible", "compatible_with_limitations", "cpu_recommended"].includes(model.compatibility_status || model.hardware_compatibility)));
  }), [models, search, category, statusFilter, compatibilityFilter]);
  const compared = compareIds.map((id) => models.find((model) => model.model_id === id)).filter((model): model is Model => Boolean(model));
  const activeCount = active.filter((item) => item.enabled).length;
  const pendingCount = tasks?.filter((task) => RUNNING_INSTALL_STATUSES.includes(task.status)).length ?? null;

  async function connectAdmin() {
    setBusy(true); setError("");
    try { await loadTasks(adminDraft); setAdminToken(adminDraft); setNotice("Administrator controls are connected for this page session only."); }
    catch (cause) { setError(messageOf(cause)); setTasks(null); }
    finally { setBusy(false); }
  }

  async function installOCR() {
    if (!adminToken) { setError("Connect the model administrator credential before installing OCRia-nano."); return; }
    if (!window.confirm("Download OCRia-nano locally through LiteParse? LiteParse will verify the model files with SHA-256. No resume will be uploaded.")) return;
    setBusy(true); setError("");
    try { const task = await modelAdminRequest<InstallTask>(base, token, adminToken, "/ocr/models/install", { method: "POST", body: JSON.stringify({ confirmed: true }) }); setTasks((current) => [task, ...(current || []).filter((item) => item.task_id !== task.task_id)]); setNotice("OCRia-nano download started. Progress is shown as LiteParse reports its current stage."); setTab("downloads"); await refresh(); }
    catch (cause) { setError(messageOf(cause)); }
    finally { setBusy(false); }
  }

  async function removeOCR() {
    if (!adminToken || !window.confirm("Remove the local OCRia-nano model files? Resume PDFs already processed will keep their stored extraction evidence.")) return;
    setBusy(true); setError("");
    try { const task = await modelAdminRequest<InstallTask>(base, token, adminToken, "/ocr/models", { method: "DELETE" }); setTasks((current) => [task, ...(current || [])]); setNotice("OCRia-nano removal started."); setTab("downloads"); await refresh(); }
    catch (cause) { setError(messageOf(cause)); }
    finally { setBusy(false); }
  }

  async function changeOCRProvider(provider: string) {
    if (!adminToken) { setError("Connect the model administrator credential before changing OCR providers."); return; }
    if (!window.confirm(`Use ${provider === "ocria-nano" ? "LiteParse + OCRia-nano" : "the existing PDF parser"} for future resume processing on this backend process?`)) return;
    setBusy(true); setError("");
    try { await modelAdminRequest(base, token, adminToken, "/ocr/providers/select", { method: "POST", body: JSON.stringify({ provider }) }); setOcrProvider(provider); setNotice("OCR provider selection updated for the running backend."); }
    catch (cause) { setError(messageOf(cause)); }
    finally { setBusy(false); }
  }

  async function runOCRTest() {
    if (!adminToken || !ocrTestResumeId.trim()) { setError("Connect administrator controls and enter a resume ID from a batch you own."); return; }
    if (!window.confirm("Queue this resume for reprocessing through the current OCRia-to-CDM pipeline? The existing extraction will be replaced.")) return;
    setBusy(true); setError(""); setOcrTestResult(null);
    try { const result = await modelAdminRequest<{ task_id: string; status: string }>(base, token, adminToken, "/ocr/test", { method: "POST", body: JSON.stringify({ resume_id: ocrTestResumeId.trim() }) }); setOcrTestTaskId(result.task_id); setNotice("OCR pipeline check queued in the existing background worker."); }
    catch (cause) { setError(messageOf(cause)); }
    finally { setBusy(false); }
  }

  async function install(model: Model) {
    if (!adminToken) { setError("Connect the model administrator credential before installing models."); return; }
    const size = model.size_bytes ? formatBytes(model.size_bytes) : "Unavailable";
    if (!window.confirm(`Install ${model.name} through the configured local Ollama service?\n\nCatalog download size: ${size}\nOllama model-store free space: ${formatBytes(hardware?.ollama_model_store_available_bytes)}\n\nActual progress will be read from Ollama. Shared layers may already exist.`)) return;
    setBusy(true); setError("");
    try {
      const task = await modelAdminRequest<InstallTask>(base, token, adminToken, "/models/install", { method: "POST", body: JSON.stringify({ model_id: model.model_id }) });
      setTasks((current) => [task, ...(current || []).filter((item) => item.task_id !== task.task_id)]);
      setNotice(`${model.name} installation was queued. Progress will update from Ollama.`); setTab("downloads"); await loadTasks(adminToken);
    } catch (cause) { setError(messageOf(cause)); }
    finally { setBusy(false); }
  }

  async function runTest(model: Model) {
    if (!adminToken) { setError("Connect the model administrator credential before testing models."); return; }
    setBusy(true); setError("");
    try {
      const testFeature = model.features.includes(feature) ? feature : model.features[0];
      if (!testFeature) { setError(`${model.name} has no testable ResumeAI feature.`); return; }
      const result = await modelAdminRequest<{ status: string; execution_duration_ms: number; error_message: string | null }>(base, token, adminToken, `/models/${encodeURIComponent(model.model_id)}/test`, { method: "POST", body: JSON.stringify({ feature: testFeature }) });
      setNotice(`${model.name} ${humanize(testFeature)} synthetic test ${result.status} · ${result.execution_duration_ms} ms${result.error_message ? ` · ${result.error_message}` : ""}`);
      await refresh();
    } catch (cause) { setError(messageOf(cause)); }
    finally { setBusy(false); }
  }

  async function removeModel(model: Model) {
    if (!adminToken) { setError("Connect the model administrator credential before removing models."); return; }
    if (model.active_features.length) { setError("Disable this model for its active feature before removing it."); return; }
    if (!window.confirm(`Remove ${model.name} from the local Ollama store?\n\nThis frees local storage, and the model must be downloaded again before it can be used.`)) return;
    setBusy(true); setError("");
    try {
      await modelAdminRequest(base, token, adminToken, `/models/${encodeURIComponent(model.model_id)}`, { method: "DELETE" });
      setNotice(`${model.name} was removed from the local Ollama store.`);
      await refresh();
    } catch (cause) { setError(messageOf(cause)); }
    finally { setBusy(false); }
  }

  async function changeActivation(model: Model, enable: boolean, targetFeature = feature) {
    if (!adminToken) { setError("Connect the model administrator credential before changing active models."); return; }
    if (!model.features.includes(targetFeature)) { setError(`${model.name} does not support ${humanize(targetFeature)}.`); return; }
    const action = enable ? "Enable" : "Disable";
    const current = active.find((item) => item.feature === targetFeature && item.enabled);
    const replacement = enable && current && current.model_id !== model.model_id ? ` This will replace ${current.model_id} as the active model for ${humanize(targetFeature)}.` : "";
    if (!window.confirm(`${action} ${model.name} for ${humanize(targetFeature)}?${replacement} This affects the selected ResumeAI feature only.`)) return;
    setBusy(true); setError("");
    try {
      await modelAdminRequest(base, token, adminToken, `/models/${encodeURIComponent(model.model_id)}/${enable ? "enable" : "disable"}`, { method: "POST", body: JSON.stringify({ feature: targetFeature }) });
      setNotice(`${model.name} ${enable ? "enabled" : "disabled"} for ${humanize(targetFeature)}.`); await refresh();
    } catch (cause) { setError(messageOf(cause)); }
    finally { setBusy(false); }
  }

  async function cancelTask(task: InstallTask) {
    if (!adminToken || !window.confirm(`Cancel the ${task.model_id} installation? Ollama may retain layers shared with other models.`)) return;
    setBusy(true); setError("");
    try { await modelAdminRequest(base, token, adminToken, `/models/install/${task.task_id}`, { method: "DELETE" }); await loadTasks(adminToken); }
    catch (cause) { setError(messageOf(cause)); }
    finally { setBusy(false); }
  }

  async function lifecycleModel(modelId: string, action: "load" | "unload") {
    if (!adminToken) return;
    if (action === "load" && !window.confirm(`Load ${modelId} into local memory? This may use substantial RAM/VRAM. ResumeAI will check current system memory first.`)) return;
    if (action === "unload" && !window.confirm(`Unload ${modelId} from local memory? Active requests will be protected.`)) return;
    setBusy(true); setError("");
    try { await modelAdminRequest(base,token,adminToken,`/llm/models/${action}`,{method:"POST",body:JSON.stringify({model_id:modelId,keep_alive_seconds:keepAliveSeconds})}); setNotice(`${modelId} ${action === "load" ? "loaded" : "unloaded"}.`); await refresh(); }
    catch(cause) { setError(messageOf(cause)); }
    finally { setBusy(false); }
  }

  async function saveConfiguration() {
    const selected = models.find((model) => model.model_id === configurationModel);
    if (!selected || !adminToken) { setError("Choose an active local model and connect administrator controls first."); return; }
    if (!window.confirm(`Apply context, temperature, timeout, concurrency and keep-alive settings to ${selected.name} for ${humanize(feature)}?`)) return;
    setBusy(true); setError("");
    try {
      await modelAdminRequest(base, token, adminToken, `/models/${encodeURIComponent(configurationModel)}/configuration`, { method: "PATCH", body: JSON.stringify({ feature, context_length: contextLength, temperature, timeout_seconds: timeoutSeconds, keep_alive_seconds: keepAliveSeconds, max_concurrent_requests: maxConcurrent, execution_mode: executionMode, ...(feature === "semantic_matching" ? { semantic_threshold: semanticThreshold } : {}) }) });
      setNotice("Model configuration saved."); await refresh();
    } catch (cause) { setError(messageOf(cause)); }
    finally { setBusy(false); }
  }

  function toggleCompare(model: Model) {
    setCompareIds((current) => current.includes(model.model_id) ? current.filter((id) => id !== model.model_id) : current.length < 4 ? [...current, model.model_id] : current);
  }

  return <>
    <PageHeader eyebrow="LOCAL AI INFRASTRUCTURE" title="Model management" description="Inspect actual installed models and hardware, then configure supported local features." action={<button className="secondary" onClick={() => void refresh()} disabled={busy}>↻ Refresh status</button>} />
    {error && <div className="alert error" role="alert">{error}</div>}{notice && <div className="alert success" role="status">{notice}</div>}
    <section className="model-admin-connect panel"><div><b>Administrator actions</b><p>Install, test, enable and configure actions require the backend model administrator token. It is kept in memory for this tab only.</p></div><div className="model-admin-input"><input type="password" autoComplete="off" aria-label="Model administrator token" value={adminDraft} onChange={(event) => setAdminDraft(event.target.value)} placeholder="MODEL_ADMIN_API_TOKEN"/><button className="secondary" disabled={!adminDraft || busy} onClick={connectAdmin}>{adminToken ? "Reconnect admin" : "Connect admin"}</button>{adminToken && <button className="text-button" onClick={() => { setAdminToken(""); setAdminDraft(""); setTasks(null); }}>Disconnect</button>}</div></section>
    <div className="model-navigation"><div className="model-tabs" role="tablist" aria-label="Main model management pages">{TABS.filter((item) => ["overview", "library", "ocr"].includes(item.id)).map((item) => <button key={item.id} role="tab" aria-selected={tab === item.id} className={tab === item.id ? "model-tab active" : "model-tab"} onClick={() => setTab(item.id)}>{item.label}</button>)}</div><details className="model-advanced-tabs"><summary>Advanced model tools</summary><div className="model-tabs" role="tablist" aria-label="Advanced model management pages">{TABS.filter((item) => !["overview", "library", "ocr"].includes(item.id)).map((item) => <button key={item.id} role="tab" aria-selected={tab === item.id} className={tab === item.id ? "model-tab active" : "model-tab"} onClick={() => setTab(item.id)}>{item.label}</button>)}</div></details></div>

    {tab === "overview" && <>
      <div className="metrics-grid model-metrics"><Metric label="Available catalog" value={models.length ? String(models.length) : "Unavailable"}/><Metric label="Installed models" value={models.length ? String(models.filter((model) => model.installed).length) : "Unavailable"}/><Metric label="Active features" value={active.length ? String(activeCount) : "Unavailable"}/><Metric label="Pending downloads" value={pendingCount === null ? "Unavailable" : String(pendingCount)}/><Metric label="Compatible options" value={models.length ? String(models.filter((model) => ["compatible", "compatible_with_limitations", "cpu_recommended"].includes(model.compatibility_status || model.hardware_compatibility)).length) : "Unavailable"}/><Metric label="Model service" value={health ? statusLabel((health.ollama as { status?: string } | undefined)?.status) : "Unavailable"}/></div>
      <div className="workspace-grid"><section className="panel"><div className="panel-heading"><div><h2>System resources</h2><p>Values come from local operating system probes and Ollama. Missing probes show as unavailable.</p></div><Badge tone={hardware?.ollama_status === "healthy" ? "green" : "amber"}>Ollama {statusLabel(hardware?.ollama_status)}</Badge></div><div className="resource-grid"><Resource label="CPU" value={hardware?.cpu_name || (hardware?.cpu_cores ? `${hardware.cpu_cores} logical cores` : null)}/><Resource label="CPU usage" value={percent(hardware?.cpu_usage_percent)}/><Resource label="RAM total / available" value={`${formatBytes(hardware?.ram_total_bytes)} / ${formatBytes(hardware?.ram_available_bytes)}`}/><Resource label="GPU" value={hardware?.gpu_name}/><Resource label="NVIDIA driver / CUDA" value={`${hardware?.gpu_driver_version || "Unavailable"} / ${hardware?.cuda_version || "Unavailable"}`}/><Resource label="VRAM available" value={formatBytes(hardware?.vram_available_bytes)}/><Resource label="Python" value={hardware?.python_version}/><Resource label="VRAM used / total" value={`${formatBytes(hardware?.vram_used_bytes)} / ${formatBytes(hardware?.vram_total_bytes)}`}/><Resource label="GPU usage" value={percent(hardware?.gpu_usage_percent)}/><Resource label="Disk free" value={`${formatBytes(hardware?.disk_available_bytes)} of ${formatBytes(hardware?.disk_total_bytes)}`}/><Resource label="Ollama model store free" value={formatBytes(hardware?.ollama_model_store_available_bytes)}/><Resource label="Ollama version" value={hardware?.ollama_version}/></div></section><section className="panel"><div className="panel-heading"><div><h2>Feature model usage</h2><p>Current project behavior</p></div></div><FeatureRow label="Resume matching" value="TF-IDF baseline + canonical skill evidence" status="Always available"/><FeatureRow label="Semantic suggestions" value={active.find(row => row.feature === "semantic_matching" && row.enabled)?.model_id || "Optional local embedding model"} status={active.find(row => row.feature === "semantic_matching" && row.enabled) ? "Local model enabled" : "Not configured"}/><FeatureRow label="Recruiter AI chat" value={active.find((row) => row.feature === "recruiter_chat" && row.enabled)?.model_id || ("Configured external LLM or deterministic fallback")} status={active.find((row) => row.feature === "recruiter_chat")?.enabled ? "Local model enabled" : "No local model enabled"}/><FeatureRow label="Resume OCR" value={statusLabel(String((health?.resume_ocr as { backend?: string } | undefined)?.backend || "Unavailable"))} status={statusLabel(String((health?.resume_ocr as { status?: string } | undefined)?.status || "Unavailable"))}/></section></div>
      <section className="panel"><div className="panel-heading"><div><h2>Recommended starting setup</h2><p>Recommendations reflect this project’s implemented features, not benchmark rankings.</p></div></div>{recommendations.map((recommendation) => <div className="recommendation-strip" key={recommendation.model_id}><Badge tone={recommendation.status === "recommended" ? "green" : "blue"}>{humanize(recommendation.status)} · {recommendation.model_id}</Badge><span>{recommendation.reason}</span></div>)}{!recommendations.length && <div className="empty-inline">Recommendations unavailable.</div>}</section>
    </>}

    {tab === "library" && <>
      {hardware && hardware.ollama_status !== "healthy" && <div className="alert error" role="status"><b>Ollama is unavailable to the backend.</b> Start the Ollama service on the same machine as the backend, check its configured <code>OLLAMA_BASE_URL</code> (default <code>http://127.0.0.1:11434</code>), then select Refresh status. Model downloads stay disabled until the connection is healthy.</div>}
      <section className="panel model-library-controls"><div className="panel-heading"><div><h2>Model library</h2><p>{models.length} catalog entries · installation state is read from local services.</p></div><label className="searchbox"><span>⌕</span><input aria-label="Search model library" placeholder="Search names, providers, capabilities" value={search} onChange={(event) => setSearch(event.target.value)}/></label></div><div className="model-filters"><label>Category<select value={category} onChange={(event) => setCategory(event.target.value)}><option value="all">All models</option><option value="ocr">OCR and documents</option><option value="language_model">Language models</option><option value="embedding_model">Embedding models</option><option value="classification">Classification</option><option value="reranking">Reranking</option><option value="matching">Existing algorithms</option></select></label><label>Installation<select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}><option value="all">All statuses</option><option value="installed">Installed</option><option value="not_installed">Not installed</option></select></label><label>Compatibility<select value={compatibilityFilter} onChange={(event) => setCompatibilityFilter(event.target.value)}><option value="all">All compatibility</option><option value="compatible">Compatible</option><option value="incompatible">Insufficient resources</option></select></label><span className="muted">Compare up to four models · {compareIds.length} selected</span></div></section>
      {compared.length > 1 && <Comparison models={compared} onClear={() => setCompareIds([])}/>}
      <div className="model-card-grid">{filteredModels.map((model) => <ModelCard key={model.model_id} model={model} selected={compareIds.includes(model.model_id)} downloadTask={tasks?.find((task) => task.model_id === model.model_id && RUNNING_INSTALL_STATUSES.includes(task.status))} onCompare={() => toggleCompare(model)} onDetails={() => setSelectedModel(model)} onInstall={() => void install(model)} onTest={() => void runTest(model)} onRemove={() => void removeModel(model)} admin={Boolean(adminToken)} busy={busy} ollamaReady={hardware?.ollama_status === "healthy"}/>)}</div>
      {!filteredModels.length && <div className="panel empty-inline">No model catalog entries match these filters.</div>}
      {selectedModel && <ModelDetails model={selectedModel} onClose={() => setSelectedModel(null)} onInstall={() => void install(selectedModel)} onTest={() => void runTest(selectedModel)} onRemove={() => void removeModel(selectedModel)} admin={Boolean(adminToken)} busy={busy} ollamaReady={hardware?.ollama_status === "healthy"}/>}
      <section className="panel selection-wizard"><div className="panel-heading"><div><h2>Feature model selection</h2><p>Only validated, installed Ollama models can be activated for these features.</p></div><Badge tone="blue">Step 1 of 2</Badge></div><div className="model-filters"><label>ResumeAI feature<select value={feature} onChange={(event) => setFeature(event.target.value)}><option value="recruiter_chat">Recruiter AI chat</option><option value="natural_language_filtering">Natural language filtering</option><option value="semantic_matching">Semantic matching suggestions</option></select></label><label>Installed model<select value={configurationModel} onChange={(event) => setConfigurationModel(event.target.value)}><option value="">Choose a model</option>{models.filter((model) => model.installed && model.features.includes(feature)).map((model) => <option key={model.model_id} value={model.model_id}>{model.name}</option>)}</select></label><button className="primary" disabled={!configurationModel || !adminToken || busy} onClick={() => { const chosen = models.find((model) => model.model_id === configurationModel); if (chosen) void changeActivation(chosen, true, feature); }}>Tested model → Enable</button></div>{feature === "semantic_matching" && <label className="semantic-threshold">Semantic review threshold<input type="number" min="0.4" max="0.99" step="0.01" value={semanticThreshold} onChange={event => setSemanticThreshold(Number(event.target.value))}/><small>Experimental threshold, not calibrated for candidate ranking. Suggestions are not requirement matches.</small></label>}<p className="footnote">Enable requires a successful synthetic test. Existing TF-IDF matching is not replaced by an LLM.</p></section>
    </>}

    {tab === "active" && <section className="panel"><div className="panel-heading"><div><h2>Active models</h2><p>Model assignments come from backend configuration. The matching baseline cannot be disabled.</p></div><label>Feature<select value={feature} onChange={(event) => setFeature(event.target.value)}><option value="recruiter_chat">Recruiter AI chat</option><option value="natural_language_filtering">Natural language filtering</option><option value="semantic_matching">Semantic matching suggestions</option></select></label></div>{active.map((item) => <div className="active-model-row" key={item.feature}><div><b>{humanize(item.feature)}</b><p>{item.model_id}</p><small>Last configuration change: {item.updated_at ? new Date(item.updated_at).toLocaleString() : "Built into ResumeAI"}</small></div><Badge tone={item.enabled ? "green" : "amber"}>{item.enabled ? "Enabled" : "Disabled"}</Badge>{(item.model_id.startsWith("gemma3:") || item.feature === "semantic_matching") && <><button className="secondary" disabled={busy || !adminToken} onClick={() => { const model = models.find((entry) => entry.model_id === item.model_id); if (model) void runTest(model); }}>Test</button><button className="secondary" disabled={busy || !adminToken} onClick={() => { const model = models.find((entry) => entry.model_id === item.model_id); if (model) void changeActivation(model, !item.enabled, item.feature); }}>{item.enabled ? "Disable" : "Enable"}</button>{item.feature !== "semantic_matching" && <><button className="secondary" disabled={busy||!adminToken} onClick={()=>void lifecycleModel(item.model_id,"load")}>Load</button><button className="secondary" disabled={busy||!adminToken} onClick={()=>void lifecycleModel(item.model_id,"unload")}>Unload</button></>}</>}</div>)}{!active.length && <div className="empty-inline">No active model configuration has been reported.</div>}<div className="advisory">The scikit-learn matching baseline remains available regardless of local chat model settings.</div></section>}
    {tab === "ocr" && <section className="panel ocr-management"><div className="panel-heading"><div><p className="eyebrow">LOCAL DOCUMENT PROCESSING</p><h2>OCR management</h2><p>OCR runs in the existing background worker. Digital pages stay on pypdf; only scanned or low-text pages use OCRia.</p></div><button className="secondary" disabled={busy} onClick={() => void refresh()}>↻ Refresh OCR status</button></div>
      <div className="model-detail-grid"><Detail label="LiteParse package" value={ocr?.package_installed ? `Installed · ${ocr.liteparse_version || "version unavailable"}` : "Not installed in the backend environment"}/><Detail label="OCRia-nano" value={ocr?.installed ? `Installed · ${ocr.model_version || "version unavailable"}` : statusLabel(ocr?.status)}/><Detail label="Verification" value={ocr?.verified ? "Verified by LiteParse model registry / SHA-256 pull" : "Not verified"}/><Detail label="Local model directory" value={ocr?.storage_path || "Unavailable"}/><Detail label="Selected provider" value={humanize(ocrProvider)}/><Detail label="Health" value={statusLabel((ocrHealth?.status as string | undefined) || "unavailable")}/><Detail label="CPU use" value={percent(ocrHealth?.cpu_usage_percent as number | null | undefined)}/><Detail label="Available RAM" value={formatBytes(ocrHealth?.ram_available_bytes as number | null | undefined)}/></div>
      {!ocr?.package_installed && <div className="alert error"><b>LiteParse is missing.</b> In the backend environment, install the optional dependency with <code>pip install -e &quot;.[ocr]&quot;</code>, then restart the API and refresh.</div>}
      <div className="assistant-actions"><label>Provider selection<select aria-label="OCR provider selection" value={ocrProvider} disabled={!adminToken || busy} onChange={(event) => void changeOCRProvider(event.target.value)}><option value="legacy">Existing parser (no OCR)</option><option value="ocria-nano" disabled={!ocr?.installed}>LiteParse + OCRia-nano</option></select></label>{!ocr?.installed ? <button className="primary" disabled={!adminToken || !ocr?.package_installed || busy} onClick={() => void installOCR()}>Download and verify OCRia-nano…</button> : <button className="danger-button" disabled={!adminToken || busy || ocrProvider === "ocria-nano"} onClick={() => void removeOCR()}>Remove local model</button>}</div>
      <p className="footnote">Model download requires the model administrator token and a separate confirmation. LiteParse weights are local and are never fetched automatically at backend startup. Provider selection is stored for the background worker. OCR waits for a worker slot, then runs in a child process with a timeout; if the OCR process hangs, it is stopped and the existing worker retry flow handles failure.</p>
      <div className="ocr-test-row"><label>Reprocess an existing resume ID<input value={ocrTestResumeId} onChange={(event) => setOcrTestResumeId(event.target.value)} placeholder="Resume UUID from a batch you own" /></label><button className="secondary" disabled={!adminToken || !ocr?.installed || ocrProvider !== "ocria-nano" || busy} onClick={() => void runOCRTest()}>Queue ingestion-to-CDM check</button></div>
      {ocrTestResult && <div className="playground-result" role="status"><b>Pipeline status: {humanize(ocrTestResult.status)}</b>{ocrTestResult.error_code && <p>{ocrTestResult.error_code}: {ocrTestResult.error_message}</p>}<p>{ocrTestResult.page_data.length} pages stored · extraction {ocrTestResult.extraction_status || "pending"}</p>{ocrTestResult.page_data.map((page) => <small className="ocr-page-result" key={page.page_number}>Page {page.page_number}: {page.extraction_provider || "unknown"}{page.model_version ? ` · ${page.model_version}` : ""} · offsets 0–{page.end_offset ?? page.text.length}</small>)}</div>}
      <h3>Recent OCR jobs and failures</h3>{ocrJobs.length ? <div className="table-wrap"><table><thead><tr><th>Resume</th><th>Task status</th><th>OCR</th><th>Pages</th><th>Error</th><th>Updated</th></tr></thead><tbody>{ocrJobs.map((job) => <tr key={job.task_id}><td><code>{job.resume_id}</code></td><td>{humanize(job.status)}</td><td>{humanize(job.ocr_status)}</td><td>{job.ocr_pages} / {job.page_count}</td><td>{job.error_code || "—"}</td><td>{job.updated_at ? new Date(job.updated_at).toLocaleString() : "—"}</td></tr>)}</tbody></table></div> : <div className="empty-inline">No OCR-backed jobs or OCR failures have been recorded yet.</div>}
    </section>}

    {tab === "downloads" && <section className="panel"><div className="panel-heading"><div><h2>Download manager</h2><p>Task progress is polled from backend records and local Ollama pull events.</p></div><button className="secondary" disabled={!adminToken || busy} onClick={() => void loadTasks(adminToken).catch((cause) => setError(messageOf(cause)))}>↻ Refresh tasks</button></div>{!adminToken ? <div className="empty-inline">Connect the model administrator credential to inspect installation task details.</div> : tasks === null ? <div className="empty-inline">Loading task history…</div> : tasks.map((task) => <DownloadTask key={task.task_id} task={task} busy={busy} onCancel={() => void cancelTask(task)} onRetry={() => { const model = models.find((item) => item.model_id === task.model_id); if (model) void install(model); }}/>) }{adminToken && tasks?.length === 0 && <div className="empty-inline">No model downloads recorded.</div>}<p className="footnote">Ollama reports progress by model layer. Downloaded and total byte counts are aggregated from those task updates; speed is shown only when measurable.</p></section>}

    {tab === "performance" && <section className="panel"><div className="panel-heading"><div><h2>Performance and health</h2><p>Only measured synthetic test latency is charted. GPU and memory metrics are system readings when a probe is available.</p></div><Badge tone={health ? "green" : "amber"}>{health ? "Live probe" : "Unavailable"}</Badge></div><div className="resource-grid"><Resource label="CPU usage" value={percent(hardware?.cpu_usage_percent)}/><Resource label="RAM available" value={formatBytes(hardware?.ram_available_bytes)}/><Resource label="GPU usage" value={percent(hardware?.gpu_usage_percent)}/><Resource label="VRAM used" value={formatBytes(hardware?.vram_used_bytes)}/><Resource label="Ollama service" value={statusLabel(hardware?.ollama_status)}/><Resource label="Ollama version" value={hardware?.ollama_version}/><Resource label="Active requests" value={runtime?.scheduler && typeof runtime.scheduler === "object" ? String((runtime.scheduler as Record<string,unknown>).active_requests ?? "Unavailable") : "Unavailable"}/><Resource label="Loaded model(s)" value={Array.isArray(runtime?.loaded_models) ? (runtime.loaded_models as Array<{name?:string}>).map(item=>item.name).filter(Boolean).join(", ") || "None reported" : "Unavailable"}/><Resource label="Latest inference" value={runtime?.scheduler && typeof runtime.scheduler === "object" && typeof (runtime.scheduler as Record<string,unknown>).last_inference_duration_ms === "number" ? `${Math.round((runtime.scheduler as Record<string,number>).last_inference_duration_ms)} ms` : "Unavailable"}/></div><h3 className="subheading">Measured synthetic inference latency</h3>{tests.filter((test) => test.execution_duration_ms !== null).length > 0 && <div className="latency-chart" role="img" aria-label="Measured inference latency for recent synthetic model tests">{tests.filter((test) => test.execution_duration_ms !== null).slice(0, 12).map((test) => { const max = Math.max(...tests.map((row) => row.execution_duration_ms || 0), 1); return <div className="latency-row" key={`chart-${test.test_run_id}`}><span>{test.model_id}</span><div><i style={{ width: `${Math.max(2, (test.execution_duration_ms || 0) / max * 100)}%` }}/></div><b>{test.execution_duration_ms} ms</b></div>; })}</div>}<h3 className="subheading">Synthetic model test history</h3>{tests.map((test) => <div className="performance-row" key={test.test_run_id}><div><b>{test.model_id}</b><small>{humanize(test.feature)} · {new Date(test.tested_at).toLocaleString()}</small></div><Badge tone={test.status === "passed" ? "green" : "red"}>{humanize(test.status)}</Badge><b>{test.execution_duration_ms === null ? "Unavailable" : `${test.execution_duration_ms} ms`}</b>{test.error_message && <small>{test.error_message}</small>}</div>)}{!tests.length && <div className="empty-inline">No model tests have been recorded. Tests use synthetic recruiter requests and no candidate resumes.</div>}</section>}

    {tab === "playground" && <section className="panel"><div className="panel-heading"><div><h2>Local model playground</h2><p>Runs a real request against your local Ollama service. No resume content is sent.</p></div><Badge tone={hardware?.ollama_status === "healthy" ? "green" : "amber"}>{hardware?.ollama_status === "healthy" ? "Ollama connected" : "Ollama offline"}</Badge></div>{hardware?.ollama_status !== "healthy" && <div className="alert error" role="status">Ollama is installed but its service is not responding. In PowerShell, run <code>ollama serve</code>, then refresh this page.</div>}<label>Installed model<select value={playgroundModel} onChange={e=>setPlaygroundModel(e.target.value)}><option value="">Choose an installed model</option>{models.filter(m=>m.install_method==="ollama"&&m.installed).map(m=><option key={m.model_id} value={m.model_id}>{m.name} ({m.model_id})</option>)}</select></label><label>Request timeout (seconds)<input type="number" min={10} max={600} value={playgroundTimeout} onChange={e=>setPlaygroundTimeout(Number(e.target.value))}/></label><label>Prompt<textarea value={playgroundPrompt} maxLength={4000} rows={5} onChange={e=>setPlaygroundPrompt(e.target.value)}/></label><button className="primary" disabled={busy||!playgroundModel||!playgroundPrompt.trim()||hardware?.ollama_status!=="healthy"} onClick={()=>void runPlayground()}>Run local inference</button>{playgroundResponse&&<div className="playground-result"><h3>Model response</h3><pre>{String(playgroundResponse.response||"")}</pre><small>{String(playgroundResponse.model_id)} · {String(playgroundResponse.duration_ms)} ms{playgroundResponse.generated_tokens?` · ${String(playgroundResponse.generated_tokens)} tokens`:""}</small></div>}</section>}

    {tab === "settings" && <div className="workspace-grid"><section className="panel"><div className="panel-heading"><div><h2>Model configuration</h2><p>Settings apply only to the selected active Ollama feature.</p></div></div><label>Feature<select value={feature} onChange={(event) => setFeature(event.target.value)}><option value="recruiter_chat">Recruiter AI chat</option><option value="natural_language_filtering">Natural language filtering</option><option value="semantic_matching">Semantic matching suggestions</option></select></label><label>Active model<select value={configurationModel} onChange={(event) => setConfigurationModel(event.target.value)}><option value="">Choose an active local model</option>{active.filter((item) => item.enabled && item.feature === feature).map((item) => <option key={item.model_id} value={item.model_id}>{item.model_id}</option>)}</select></label><div className="model-config-grid"><label>Context length<input type="number" min={512} max={128000} step={512} value={contextLength} onChange={(event) => setContextLength(Number(event.target.value))}/></label><label>Temperature<input type="number" min={0} max={2} step={0.1} value={temperature} onChange={(event) => setTemperature(Number(event.target.value))}/></label><label>Timeout (seconds)<input type="number" min={1} max={600} value={timeoutSeconds} onChange={(event) => setTimeoutSeconds(Number(event.target.value))}/></label><label>Keep alive (seconds)<input type="number" min={0} max={3600} value={keepAliveSeconds} onChange={(event) => setKeepAliveSeconds(Number(event.target.value))}/></label><label>Concurrent requests<input type="number" min={1} max={4} value={maxConcurrent} onChange={event=>setMaxConcurrent(Number(event.target.value))}/></label><label>Execution mode<select value={executionMode} onChange={event=>setExecutionMode(event.target.value)}><option value="auto">Automatic (Ollama)</option><option value="cpu">CPU preferred</option><option value="gpu">GPU preferred</option></select></label></div>{feature === "semantic_matching" && <label className="semantic-threshold">Semantic review threshold<input type="number" min="0.4" max="0.99" step="0.01" value={semanticThreshold} onChange={event => setSemanticThreshold(Number(event.target.value))}/><small>Uncalibrated reviewer suggestions only; not a ranking threshold.</small></label>}<button className="primary" disabled={!adminToken || !configurationModel || busy} onClick={() => void saveConfiguration()}>Save model configuration</button><p className="footnote">Values are validated by the API. This panel does not expose shell commands or filesystem paths.</p></section><section className="panel"><div className="panel-heading"><div><h2>Supported project features</h2><p>The catalog separates implemented behavior from optional integrations.</p></div></div><FeatureRow label="Resume matching" value="TF-IDF cosine similarity + skill evidence" status="Built in; active"/><FeatureRow label="Recruiter AI chat" value="Configured external provider, optional local Ollama, or deterministic fallback" status="Supported"/><FeatureRow label="Resume OCR" value="Legacy parser by default; LiteParse/OCRia optional" status={statusLabel((health?.resume_ocr as { status?: string } | undefined)?.status)}/><FeatureRow label="Semantic embeddings" value="Optional local embedding model; suggestions require recruiter review" status="Implemented baseline integration"/></section></div>}
  </>;
}

function ModelCard({ model, selected, downloadTask, onCompare, onDetails, onInstall, onTest, onRemove, admin, busy, ollamaReady }: { model: Model; selected: boolean; downloadTask?: InstallTask; onCompare: () => void; onDetails: () => void; onInstall: () => void; onTest: () => void; onRemove: () => void; admin: boolean; busy: boolean; ollamaReady: boolean }) {
  const downloadRunning = Boolean(downloadTask);
  return <article className="model-card panel"><div className="model-card-top"><Badge tone={categoryTone(model.category)}>{humanize(model.category)}</Badge><Badge tone={model.recommendation_status === "baseline" ? "green" : "blue"}>{humanize(model.recommendation_status)}</Badge><Badge tone={model.hardware_compatibility === "compatible" ? "green" : model.hardware_compatibility === "insufficient_resources" ? "red" : "amber"}>{humanize(model.hardware_compatibility)}</Badge><Badge tone={model.compatibility_status === "compatible" ? "green" : model.compatibility_status === "insufficient_ram" || model.compatibility_status === "insufficient_disk" ? "red" : "amber"}>{humanize(model.compatibility_status || "unknown")}</Badge>{model.install_method === "ollama" && <Badge tone={model.tested ? "green" : "gray"}>{model.tested ? "Test passed" : "Not tested"}</Badge>}</div><h2>{model.name}</h2><p className="muted">{model.provider} · {model.version}</p><p>{model.purpose}</p><div className="model-meta"><span>Size <b>{formatBytes(model.installed_size_bytes ?? model.size_bytes)}</b></span><span>Status <b>{downloadRunning ? `Downloading${downloadTask?.progress_percent == null ? "" : ` · ${downloadTask.progress_percent}%`}` : model.installed ? "Installed" : model.install_method === "ollama" ? "Not installed" : model.install_method === "manual_optional_dependency" ? "Optional setup" : "Bundled"}</b></span></div>{downloadRunning && <div className="card-download-progress"><progress max={100} value={downloadTask?.progress_percent ?? undefined} aria-label={`${model.name} download progress`}/><small>{downloadTask?.message || "Waiting for Ollama pull progress"}</small></div>}<div className="model-card-actions"><button className="secondary" onClick={onDetails}>View details</button><label className="compare-control"><input type="checkbox" checked={selected} onChange={onCompare}/> Compare</label>{model.install_method === "ollama" && !model.installed && <button className="primary" disabled={!admin || !ollamaReady || busy || downloadRunning} onClick={onInstall}>{downloadRunning ? "Downloading…" : "Download"}</button>}{model.install_method === "ollama" && model.installed && <><button className="secondary" disabled={!admin || busy} onClick={onTest}>Test</button><button className="danger-button" disabled={!admin || busy || model.active_features.length > 0} title={model.active_features.length > 0 ? "Disable this model before removing it" : "Remove local model files"} onClick={onRemove}>Remove</button></>}</div>{model.active_features.length > 0 && <small className="model-active-label">Active for {model.active_features.map(humanize).join(", ")}</small>}<small className="model-source-label">{model.size_source} · {model.requirements_confidence === "estimate" ? "hardware requirements estimated" : model.requirements_confidence}</small></article>;
}

function ModelDetails({ model, onClose, onInstall, onTest, onRemove, admin, busy, ollamaReady }: { model: Model; onClose: () => void; onInstall: () => void; onTest: () => void; onRemove: () => void; admin: boolean; busy: boolean; ollamaReady: boolean }) {
  return <div className="model-modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}><section className="model-modal panel" role="dialog" aria-modal="true" aria-labelledby="model-details-title"><div className="panel-heading"><div><p className="eyebrow">MODEL DETAILS</p><h2 id="model-details-title">{model.name}</h2></div><button className="icon-button" aria-label="Close model details" onClick={onClose}>×</button></div><p>{model.purpose}</p><div className="model-detail-grid"><Detail label="Provider" value={model.provider}/><Detail label="Version" value={model.version}/><Detail label="Architecture" value={model.architecture}/><Detail label="Quantization" value={model.quantization || "Not reported"}/><Detail label="Download size" value={`${formatBytes(model.size_bytes)} · ${model.size_source}`}/><Detail label="Context" value={model.context_length ? `${model.context_length.toLocaleString()} tokens · ${model.context_source}` : "Unavailable / not applicable"}/><Detail label="Minimum RAM" value={`${formatBytes(model.minimum_ram_bytes)} · ${model.requirements_confidence}`}/><Detail label="Recommended RAM" value={`${formatBytes(model.recommended_ram_bytes)} · ${model.requirements_confidence}`}/><Detail label="Minimum VRAM" value={formatBytes(model.minimum_vram_bytes)}/><Detail label="Compatibility" value={`${humanize(model.compatibility_status || model.hardware_compatibility)} · ${model.hardware_reason} Disk: ${model.disk_reason || "Unavailable"}`}/><Detail label="Runtime" value={model.install_method}/><Detail label="License" value={model.license}/><Detail label="Current status" value={model.installed ? "Installed" : "Not installed"}/></div><div><b>Supported tasks</b><ul>{model.supported_tasks.map((task) => <li key={task}>{task}</li>)}</ul></div><section className="why-model"><h3>Why ResumeAI uses this option</h3><p>{model.model_id === "resumeai:tfidf-baseline" ? "This is the existing explainable candidate matching algorithm. It remains separate from language models." : model.model_id.startsWith("gemma3:") ? "This optional model interprets recruiter language into validated filter JSON. The existing ML matcher still computes candidate evidence." : model.model_id === "embeddinggemma" ? "This optional local embedding model adds uncalibrated passage suggestions for recruiter review; it does not change matched requirement status." : "This optional adapter processes scanned PDFs locally when installed and explicitly configured."}</p><p>{model.model_id === "gemma3:1b" ? "The 1B option uses less catalog storage than the 4B variant. It still needs local RAM and Ollama." : model.model_id === "gemma3:4b" ? "This catalog variant is larger and may need more resources; exact machine compatibility remains partly estimated." : "If this component is unavailable, ResumeAI continues with its existing parser or matching implementation."}</p></section><div className="assistant-actions">{model.documentation_url && <a className="secondary" href={model.documentation_url} target="_blank" rel="noreferrer">Documentation ↗</a>}{model.license_url && <a className="secondary" href={model.license_url} target="_blank" rel="noreferrer">License ↗</a>}{model.install_method === "ollama" && !model.installed && <button className="primary" disabled={!admin || !ollamaReady || busy} onClick={onInstall}>Confirm download…</button>}{model.install_method === "ollama" && model.installed && <><button className="primary" disabled={!admin || busy} onClick={onTest}>Run synthetic test</button><button className="danger-button" disabled={!admin || busy || model.active_features.length > 0} onClick={onRemove}>Remove local model</button></>}</div></section></div>;
}

function Comparison({ models, onClear }: { models: Model[]; onClear: () => void }) {
  const fields: Array<[string, (model: Model) => string]> = [
    ["Provider", (model) => model.provider], ["Purpose", (model) => model.purpose],
    ["Download size", (model) => formatBytes(model.size_bytes)], ["RAM estimate", (model) => `${formatBytes(model.minimum_ram_bytes)} min · ${formatBytes(model.recommended_ram_bytes)} recommended`],
    ["VRAM", (model) => formatBytes(model.minimum_vram_bytes)], ["Context", (model) => model.context_length ? `${model.context_length.toLocaleString()} · ${model.context_source}` : "Unavailable"],
    ["CPU / GPU benchmark", () => "Unavailable · no benchmark recorded"], ["License", (model) => model.license],
    ["Install method", (model) => model.install_method], ["Machine compatibility", (model) => `${humanize(model.compatibility_status || model.hardware_compatibility)} · ${model.hardware_reason} Disk: ${model.disk_reason || "Unavailable"}`],
  ];
  return <section className="panel model-comparison"><div className="panel-heading"><div><h2>Model comparison</h2><p>Catalog values and estimates are shown without inventing benchmark scores.</p></div><button className="text-button" onClick={onClear}>Clear comparison</button></div><div className="table-wrap"><table><thead><tr><th>Capability</th>{models.map((model) => <th key={model.model_id}>{model.name}</th>)}</tr></thead><tbody>{fields.map(([label, value]) => <tr key={label}><th>{label}</th>{models.map((model) => <td key={model.model_id}>{value(model)}</td>)}</tr>)}</tbody></table></div></section>;
}

function DownloadTask({ task, busy, onCancel, onRetry }: { task: InstallTask; busy: boolean; onCancel: () => void; onRetry: () => void }) {
  const running = RUNNING_INSTALL_STATUSES.includes(task.status);
  const ocrInstall = task.model_id.startsWith("liteparse:");
  const statusCopy: Record<string, string> = { waiting: "Queued for local model management", downloading: ocrInstall ? "Downloading OCRia-nano through LiteParse" : "Receiving model layers from Ollama", installing: "Preparing local model files", verifying: ocrInstall ? "Verifying OCRia-nano model files" : "Verifying downloaded model", cancelling: "Stopping the local model pull", removing: "Removing local model files" };
  return <article className="download-task"><div className="download-task-head"><div><b>{task.model_id}</b><small>{statusCopy[task.status] || task.message}</small></div><Badge tone={task.status === "completed" ? "green" : task.status === "failed" ? "red" : task.status === "cancelled" ? "gray" : "blue"}>{humanize(task.status)}</Badge></div>{(running || task.progress_percent !== null) && <progress max={100} value={task.progress_percent ?? undefined} aria-label={`${task.model_id} download progress`}/>}<div className="download-task-meta"><span>{task.progress_percent === null ? running ? "Connecting / progress not yet reported" : "Progress unavailable" : `${task.progress_percent}%`}</span><span>{formatBytes(task.downloaded_bytes)} / {formatBytes(task.total_bytes)}</span><span>{task.speed_bytes_per_second === null ? "Speed unavailable" : `${formatBytes(task.speed_bytes_per_second)}/s`}</span><span>{task.estimated_remaining_seconds == null ? "ETA unavailable" : `${task.estimated_remaining_seconds}s remaining`}</span></div>{task.error_message && <div className="alert error" role="alert">{task.error_message}</div>}<div className="assistant-actions">{running && task.status !== "removing" && <button className="secondary" disabled={busy} onClick={onCancel}>Cancel</button>}{["failed", "cancelled"].includes(task.status) && <button className="secondary" disabled={busy} onClick={onRetry}>Retry download</button>}<small>Updated {new Date(task.updated_at).toLocaleTimeString()}</small></div></article>;
}

function modelAdminRequest<T = unknown>(base: string, recruiterToken: string, adminToken: string, path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers); headers.set("X-Model-Admin-Token", adminToken);
  return apiRequest<T>(base, recruiterToken, path, { ...init, headers });
}
function Metric({ label, value }: { label: string; value: string }) { return <article className="metric-card"><span className="metric-label">{label}</span><b className="metric-value model-metric-value">{value}</b></article>; }
function Resource({ label, value }: { label: string; value: string | null | undefined }) { return <div className="resource-cell"><span>{label}</span><b>{value || "Unavailable"}</b></div>; }
function FeatureRow({ label, value, status }: { label: string; value: string; status: string }) { return <div className="feature-model-row"><div><b>{label}</b><small>{value}</small></div><Badge tone={status.toLowerCase().includes("active") || status.toLowerCase().includes("enabled") ? "green" : "gray"}>{status}</Badge></div>; }
function Detail({ label, value }: { label: string; value: string }) { return <div className="model-detail-cell"><span>{label}</span><b>{value || "Unavailable"}</b></div>; }
function humanize(value: string) { return value.replaceAll("_", " ").replaceAll(":", " · ").replace(/\b\w/g, (letter) => letter.toUpperCase()); }
function formatBytes(value: number | null | undefined) { if (value === null || value === undefined || !Number.isFinite(value)) return "Unavailable"; const units = ["B", "KB", "MB", "GB", "TB"]; let amount = value; let unit = 0; while (amount >= 1000 && unit < units.length - 1) { amount /= 1000; unit++; } return `${amount.toFixed(unit ? 1 : 0)} ${units[unit]}`; }
function percent(value: number | null | undefined) { return value === null || value === undefined ? "Unavailable" : `${Math.round(value)}%`; }
function statusLabel(value: string | undefined) { return value ? humanize(value) : "Unavailable"; }
function categoryTone(category: string) { return category === "matching" ? "green" : category === "language_model" ? "blue" : "gray"; }
function messageOf(cause: unknown) { return cause instanceof Error ? cause.message : "The model management request failed."; }

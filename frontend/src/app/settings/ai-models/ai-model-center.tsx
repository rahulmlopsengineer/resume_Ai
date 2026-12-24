"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Cloud,
  Cpu,
  Download,
  HardDrive,
  KeyRound,
  Laptop,
  Layers,
  RefreshCw,
  Search,
  Server,
  Settings2,
  ShieldCheck,
  Sparkles,
  Trash2,
  XCircle,
} from "lucide-react";
import { Badge, PageHeader, useAuth } from "../../components";
import {
  activateAIProvider,
  compatibilityMeta,
  deleteGroqConfig,
  fetchProviders,
  fetchUnifiedCatalog,
  formatBytes,
  runAIInference,
  saveGroqConfig,
  testGroqConnection,
  type AIProviderSummary,
  type ProvidersListResponse,
  type UnifiedModelEntry,
} from "@/lib/ai-models";
import {
  activateCompanionModel,
  cancelCompanionDownload,
  deleteCompanionModel,
  getCompanionCatalog,
  getCompanionDownloads,
  getCompanionHardware,
  getCompanionModels,
  getCompanionStatus,
  pairCompanion,
  runCompanionInference,
  startCompanionDownload,
  streamCompanionDownloadEvents,
  type CompanionDownload,
  type CompanionHardware,
  type CompanionInstalledModel,
  type CompanionStatus,
} from "@/lib/companion";
import { DeleteConfirmDialog, ModelDetailsModal } from "./model-center-modals";

type TabId = "overview" | "library" | "downloads" | "installed" | "settings" | "hardware";

const TABS: Array<{ id: TabId; label: string }> = [
  { id: "overview", label: "Overview" },
  { id: "library", label: "Model Library" },
  { id: "downloads", label: "Downloads" },
  { id: "installed", label: "Installed Models" },
  { id: "settings", label: "Provider Settings" },
  { id: "hardware", label: "Hardware Monitor" },
];

export default function AIModelCenterClient() {
  const { base, token, companionUrl, companionToken, setCompanionConnection, disconnectCompanion } = useAuth();

  const [tab, setTab] = useState<TabId>("overview");
  const [providersData, setProvidersData] = useState<ProvidersListResponse | null>(null);
  const [catalog, setCatalog] = useState<UnifiedModelEntry[]>([]);
  const [companionStatus, setCompanionStatus] = useState<CompanionStatus | null>(null);
  const [companionHardware, setCompanionHardware] = useState<CompanionHardware | null>(null);
  const [companionModels, setCompanionModels] = useState<CompanionInstalledModel[]>([]);
  const [companionCatalog, setCompanionCatalog] = useState<Record<string, Record<string, unknown>>>({});
  const [downloads, setDownloads] = useState<CompanionDownload[]>([]);

  // Filters
  const [search, setSearch] = useState("");
  const [providerFilter, setProviderFilter] = useState("all");
  const [familyFilter, setFamilyFilter] = useState("all");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [compatFilter, setCompatFilter] = useState("all");

  // Forms
  const [groqApiKeyInput, setGroqApiKeyInput] = useState("");
  const [groqModelInput, setGroqModelInput] = useState("llama-3.3-70b-versatile");
  const [groqBaseUrlInput, setGroqBaseUrlInput] = useState("");
  const [companionUrlDraft, setCompanionUrlDraft] = useState(companionUrl);
  const [pairingCodeInput, setPairingCodeInput] = useState("");
  const [ollamaDefaultModel, setOllamaDefaultModel] = useState("");
  const [testPrompt, setTestPrompt] = useState("Reply in one short sentence confirming inference works.");
  const [inferenceOutput, setInferenceOutput] = useState<string | null>(null);

  // Modals & UI feedback
  const [selectedModel, setSelectedModel] = useState<UnifiedModelEntry | null>(null);
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const activeStreamsRef = useRef<Map<string, AbortController>>(new Map());

  const refreshCloud = useCallback(async () => {
    const [prov, cat] = await Promise.all([
      fetchProviders(base, token),
      fetchUnifiedCatalog(base, token),
    ]);
    setProvidersData(prov);
    setCatalog(cat.items);
    const groqProv = prov.providers.find((p) => p.provider_id === "groq");
    if (groqProv?.selected_model) setGroqModelInput(groqProv.selected_model);
    const ollamaProv = prov.providers.find((p) => p.provider_id === "ollama");
    if (ollamaProv?.selected_model) setOllamaDefaultModel(ollamaProv.selected_model);
  }, [base, token]);

  const refreshCompanion = useCallback(async () => {
    try {
      const status = await getCompanionStatus(companionUrl);
      setCompanionStatus(status);
      if (!companionToken) {
        setCompanionHardware(null);
        setCompanionModels([]);
        setCompanionCatalog({});
        return;
      }
      const [hw, mods, compCat, dls] = await Promise.all([
        getCompanionHardware(companionUrl, companionToken),
        getCompanionModels(companionUrl, companionToken),
        getCompanionCatalog(companionUrl, companionToken),
        getCompanionDownloads(companionUrl, companionToken),
      ]);
      setCompanionHardware(hw);
      setCompanionModels(mods.items);
      const map: Record<string, Record<string, unknown>> = {};
      for (const row of compCat.items) {
        if (typeof row.model_id === "string") map[row.model_id] = row;
      }
      setCompanionCatalog(map);
      setDownloads(dls.items);
      if (mods.active_model) setOllamaDefaultModel(mods.active_model);
    } catch {
      setCompanionStatus(null);
    }
  }, [companionUrl, companionToken]);

  const refreshAll = useCallback(async () => {
    setError("");
    try {
      await Promise.all([refreshCloud(), refreshCompanion()]);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load AI Model Center state.");
    }
  }, [refreshCloud, refreshCompanion]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void refreshAll();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [refreshAll]);

  useEffect(() => {
    const streams = activeStreamsRef.current;
    return () => {
      for (const controller of streams.values()) {
        controller.abort();
      }
      streams.clear();
    };
  }, []);

  const subscribeToDownload = useCallback(
    (downloadId: string) => {
      if (!companionToken || activeStreamsRef.current.has(downloadId)) return;
      const controller = new AbortController();
      activeStreamsRef.current.set(downloadId, controller);
      void streamCompanionDownloadEvents(
        companionUrl,
        companionToken,
        downloadId,
        (evt) => {
          if (evt.download) {
            const updated = evt.download;
            setDownloads((prev) => [updated, ...prev.filter((d) => d.download_id !== updated.download_id)]);
            if (["Installed", "Failed", "Cancelled"].includes(updated.status)) {
              controller.abort();
              activeStreamsRef.current.delete(downloadId);
              void refreshCompanion();
            }
          }
        },
        controller.signal,
      ).catch(() => {
        activeStreamsRef.current.delete(downloadId);
      });
    },
    [companionUrl, companionToken, refreshCompanion],
  );

  // Merge cloud catalog metadata with live Local Companion installation/hardware compatibility when paired
  const mergedCatalog = useMemo(() => {
    const installedSet = new Set(companionModels.map((m) => m.model_id));
    const installedMap = new Map(companionModels.map((m) => [m.model_id, m]));
    return catalog.map((item) => {
      if (item.install_method !== "ollama") return item;
      const compItem = companionCatalog[item.model_id];
      const liveInstalled = companionToken ? installedSet.has(item.model_id) : item.installed;
      const liveModel = installedMap.get(item.model_id);
      return {
        ...item,
        installed: liveInstalled,
        installed_size_bytes: liveModel?.size_bytes ?? item.installed_size_bytes,
        quantization: liveModel?.quantization ?? item.quantization,
        compatibility_status:
          (typeof compItem?.compatibility_status === "string" ? compItem.compatibility_status : undefined) ||
          item.compatibility_status,
        hardware_reason:
          (typeof compItem?.compatibility_reason === "string" ? compItem.compatibility_reason : undefined) ||
          item.hardware_reason,
      };
    });
  }, [catalog, companionModels, companionCatalog, companionToken]);

  const filteredModels = useMemo(() => {
    return mergedCatalog.filter((model) => {
      const haystack = `${model.name} ${model.model_id} ${model.provider} ${model.family || ""} ${model.purpose} ${model.category}`.toLowerCase();
      if (search && !haystack.includes(search.toLowerCase())) return false;
      if (providerFilter !== "all" && model.provider_id !== providerFilter) return false;
      if (familyFilter !== "all" && (model.family || "").toLowerCase() !== familyFilter.toLowerCase()) return false;
      if (categoryFilter !== "all" && model.category !== categoryFilter) return false;
      if (compatFilter !== "all") {
        const c = model.compatibility_status || model.hardware_compatibility;
        if (compatFilter === "compatible" && !["compatible", "compatible_with_limitations", "cpu_recommended"].includes(c)) return false;
        if (compatFilter === "incompatible" && ["compatible", "compatible_with_limitations", "cpu_recommended"].includes(c)) return false;
      }
      return true;
    });
  }, [mergedCatalog, search, providerFilter, familyFilter, categoryFilter, compatFilter]);

  const families = useMemo(
    () => Array.from(new Set(mergedCatalog.map((m) => m.family).filter((f): f is string => Boolean(f)))),
    [mergedCatalog],
  );

  const groqProvider: AIProviderSummary | undefined = providersData?.providers.find((p) => p.provider_id === "groq");
  const ollamaProvider: AIProviderSummary | undefined = providersData?.providers.find((p) => p.provider_id === "ollama");
  const activeProviderId = providersData?.active_provider || "demo";
  const activeModelId = providersData?.active_model || "resumeai:deterministic-demo";
  const totalLocalStorageUsed = companionModels.reduce((acc, m) => acc + (m.size_bytes || 0), 0);
  const companionConnected = Boolean(companionToken && companionStatus?.companion_status === "healthy");
  const ollamaReady = companionConnected && companionStatus?.ollama_status === "healthy";

  async function handlePairCompanion() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const res = await pairCompanion(companionUrlDraft, pairingCodeInput);
      setCompanionConnection(companionUrlDraft, res.token);
      setPairingCodeInput("");
      setNotice("Local Companion paired for this browser session.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not pair with Local Companion.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveGroq() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await saveGroqConfig(base, token, {
        ...(groqApiKeyInput.trim() ? { api_key: groqApiKeyInput.trim() } : {}),
        selected_model: groqModelInput,
        ...(groqBaseUrlInput.trim() ? { base_url: groqBaseUrlInput.trim() } : {}),
      });
      setGroqApiKeyInput("");
      setNotice("Groq Cloud configuration saved securely on the backend.");
      await refreshCloud();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save Groq configuration.");
    } finally {
      setBusy(false);
    }
  }

  async function handleTestGroq() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const res = await testGroqConnection(base, token, {
        ...(groqApiKeyInput.trim() ? { api_key: groqApiKeyInput.trim() } : {}),
        selected_model: groqModelInput,
      });
      if (res.connected) {
        setNotice(res.message);
      } else {
        setError(`${res.message}${res.actionable_hint ? ` ${res.actionable_hint}` : ""}`);
      }
      await refreshCloud();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Groq connection test failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRemoveGroq() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await deleteGroqConfig(base, token);
      setGroqApiKeyInput("");
      setNotice("Groq Cloud credentials removed.");
      await refreshCloud();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not remove Groq configuration.");
    } finally {
      setBusy(false);
    }
  }

  async function handleActivateProvider(providerId: "groq" | "ollama" | "demo", modelId?: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (providerId === "ollama") {
        const chosen = modelId || ollamaDefaultModel;
        if (!chosen) {
          throw new Error("Select an installed local Ollama model first.");
        }
        if (companionConnected) {
          await activateCompanionModel(companionUrl, companionToken, chosen);
        }
        await activateAIProvider(base, token, {
          provider_id: "ollama",
          model_id: chosen,
          verify_availability: true,
          companion_verified: companionConnected,
        });
        setNotice(`Activated Local Gemma (${chosen}).`);
      } else if (providerId === "groq") {
        const chosen = (modelId || groqModelInput).replace(/^groq:/, "");
        await activateAIProvider(base, token, {
          provider_id: "groq",
          model_id: chosen,
          verify_availability: true,
        });
        setNotice(`Activated Groq Cloud (${chosen}).`);
      } else {
        await activateAIProvider(base, token, { provider_id: "demo", verify_availability: false });
        setNotice("Demo Mode activated. ResumeAI is running deterministically with zero external AI calls.");
      }
      await Promise.all([refreshCloud(), refreshCompanion()]);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not activate provider.");
    } finally {
      setBusy(false);
    }
  }

  async function handleStartDownload(model: UnifiedModelEntry) {
    if (!companionConnected) {
      setError("Connect and pair the Windows Local Companion in Provider Settings before downloading local models.");
      setTab("settings");
      return;
    }
    const compat = compatibilityMeta(model.compatibility_status || model.hardware_compatibility);
    if (compat.tone === "red") {
      setError(`Download blocked: ${model.hardware_reason}`);
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const dl = await startCompanionDownload(companionUrl, companionToken, model.model_id);
      setDownloads((prev) => [dl, ...prev.filter((d) => d.download_id !== dl.download_id)]);
      subscribeToDownload(dl.download_id);
      setNotice(`Started downloading ${model.name} via Local Companion.`);
      setTab("downloads");
      setSelectedModel(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not start model download.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCancelDownload(downloadId: string) {
    if (!companionConnected) return;
    setBusy(true);
    setError("");
    try {
      const updated = await cancelCompanionDownload(companionUrl, companionToken, downloadId);
      setDownloads((prev) => prev.map((d) => (d.download_id === downloadId ? updated : d)));
      setNotice(`Cancelled ${updated.model_id}.`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not cancel download.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteLocalModel(modelId: string) {
    if (!companionConnected) return;
    setBusy(true);
    setError("");
    try {
      await deleteCompanionModel(companionUrl, companionToken, modelId);
      setPendingDeleteId(null);
      setSelectedModel(null);
      setNotice(`Deleted ${modelId} from local Ollama.`);
      await refreshCompanion();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not delete local model.");
    } finally {
      setBusy(false);
    }
  }

  async function handleTestLocalInference(modelId?: string) {
    setBusy(true);
    setError("");
    setInferenceOutput(null);
    try {
      if (companionConnected && (modelId || ollamaDefaultModel)) {
        const res = await runCompanionInference(companionUrl, companionToken, {
          model_id: modelId || ollamaDefaultModel,
          prompt: testPrompt,
        });
        setInferenceOutput(`Local Companion (${res.model_id}, ${res.duration_ms} ms): ${res.content}`);
      } else {
        const res = await runAIInference(base, token, {
          prompt: testPrompt,
          provider_id: activeProviderId,
          model_id: modelId,
        });
        setInferenceOutput(`${res.provider_label} (${res.model_id}, ${res.duration_ms} ms): ${res.content}`);
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Inference test failed.");
    } finally {
      setBusy(false);
    }
  }

  const activeProviderLabel =
    activeProviderId === "groq" ? "Groq Cloud" : activeProviderId === "ollama" ? "Local Ollama" : "Demo Mode";

  return (
    <div className="aimc-root">
      <PageHeader
        eyebrow="SETTINGS · AI MODEL CENTER"
        title="AI Model Center"
        description="Manage your cloud AI providers and local models in one place."
        action={
          <button className="secondary" onClick={() => void refreshAll()} disabled={busy}>
            <RefreshCw size={14} /> Refresh status
          </button>
        }
      />

      {/* Active Status Strip */}
      <section className="panel aimc-status-strip" aria-label="Active AI configuration">
        <div className="aimc-status-item">
          <span>Active provider</span>
          <b>
            {activeProviderId === "groq" ? <Cloud size={14} /> : activeProviderId === "ollama" ? <Cpu size={14} /> : <Sparkles size={14} />}{" "}
            {activeProviderLabel}
          </b>
        </div>
        <div className="aimc-status-item">
          <span>Active model</span>
          <b>{activeModelId}</b>
        </div>
        <div className="aimc-status-item">
          <span>Provider connection</span>
          <Badge
            tone={
              activeProviderId === "demo"
                ? "green"
                : activeProviderId === "groq"
                  ? groqProvider?.status === "connected"
                    ? "green"
                    : groqProvider?.api_key_configured
                      ? "amber"
                      : "red"
                  : ollamaReady
                    ? "green"
                    : "amber"
            }
          >
            {activeProviderId === "demo"
              ? "Available"
              : activeProviderId === "groq"
                ? groqProvider?.status === "connected"
                  ? "Connected"
                  : groqProvider?.api_key_configured
                    ? "Configured (untested)"
                    : "Disconnected"
                : ollamaReady
                  ? "Connected via Companion"
                  : "Local Companion required"}
          </Badge>
        </div>
        <div className="aimc-status-item">
          <span>Local runtime</span>
          <Badge tone={ollamaReady ? "green" : companionConnected ? "amber" : "gray"}>
            {ollamaReady
              ? `Ollama ${companionStatus?.ollama_version || "Ready"}`
              : companionConnected
                ? "Ollama not running"
                : companionStatus
                  ? "Companion unpaired"
                  : "Companion offline"}
          </Badge>
        </div>
      </section>

      <section className="panel aimc-privacy-note" aria-label="Prompt and document processing disclosure">
        <p className="muted" style={{ margin: 0 }}>
          <b>Where data is processed:</b>{" "}
          {activeProviderId === "groq"
            ? "Recruiter prompts are sent to Groq Cloud API. Uploaded resume documents stay in private ResumeAI storage and are never sent to Groq."
            : activeProviderId === "ollama"
              ? "Prompts are processed locally on your Windows machine through Local Companion and Local Ollama. Resume documents remain in private ResumeAI storage."
              : "Demo Mode runs deterministically on the ResumeAI backend with no external AI calls. Resume matching always uses the independent TF-IDF and skill-evidence engine."}
        </p>
      </section>

      {error && (
        <div className="alert error aimc-inline-alert" role="alert">
          <AlertCircle size={16} /> <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="alert success aimc-inline-alert" role="status">
          <CheckCircle2 size={16} /> <span>{notice}</span>
        </div>
      )}

      {/* Navigation Tabs */}
      <nav className="model-tabs aimc-tabs" role="tablist" aria-label="AI Model Center sections">
        {TABS.map((item) => (
          <button
            key={item.id}
            role="tab"
            aria-selected={tab === item.id}
            className={tab === item.id ? "model-tab active" : "model-tab"}
            onClick={() => setTab(item.id)}
          >
            {item.label}
          </button>
        ))}
      </nav>

      {/* TAB 1: OVERVIEW */}
      {tab === "overview" && (
        <div className="aimc-stack">
          <div className="aimc-provider-grid">
            {/* Card 1: Groq Cloud */}
            <article className="panel aimc-provider-card">
              <div className="aimc-card-head">
                <div className="aimc-card-title">
                  <span className="metric-icon blue"><Cloud size={17} /></span>
                  <div>
                    <h2>Groq Cloud</h2>
                    <small className="muted">Cloud inference · prompts sent to Groq</small>
                  </div>
                </div>
                <Badge tone={groqProvider?.status === "connected" ? "green" : groqProvider?.api_key_configured ? "amber" : "gray"}>
                  {groqProvider?.status === "connected" ? "Connected" : groqProvider?.api_key_configured ? "Configured" : "Disconnected"}
                </Badge>
              </div>
              <div className="aimc-kv-list">
                <div><span>Selected model</span><b>{groqProvider?.selected_model || groqModelInput}</b></div>
                <div><span>API key</span><b>{groqProvider?.api_key_configured ? groqProvider.api_key_masked || "Configured" : "Not configured"}</b></div>
              </div>
              <div className="aimc-card-actions">
                <button className="secondary" disabled={busy || !groqProvider?.api_key_configured} onClick={() => void handleTestGroq()}>
                  Test connection
                </button>
                <button className="secondary" onClick={() => setTab("settings")}>
                  Configure
                </button>
                <button
                  className="primary"
                  disabled={busy || !groqProvider?.api_key_configured || activeProviderId === "groq"}
                  onClick={() => void handleActivateProvider("groq")}
                >
                  {activeProviderId === "groq" ? "Active" : "Activate"}
                </button>
              </div>
            </article>

            {/* Card 2: Local AI */}
            <article className="panel aimc-provider-card">
              <div className="aimc-card-head">
                <div className="aimc-card-title">
                  <span className="metric-icon violet"><Laptop size={17} /></span>
                  <div>
                    <h2>Local AI</h2>
                    <small className="muted">Local Ollama via Windows Companion</small>
                  </div>
                </div>
                <Badge tone={ollamaReady ? "green" : companionConnected ? "amber" : "gray"}>
                  {ollamaReady ? "Connected" : companionConnected ? "Ollama offline" : "Disconnected"}
                </Badge>
              </div>
              <div className="aimc-kv-list">
                <div><span>Local companion</span><b>{companionConnected ? "Paired" : companionStatus ? "Unpaired" : "Not reachable"}</b></div>
                <div><span>Ollama status</span><b>{companionStatus?.ollama_status || ollamaProvider?.status || "Unavailable"}</b></div>
                <div><span>Installed models</span><b>{companionConnected ? String(companionModels.length) : "Unavailable"}</b></div>
                <div><span>Storage used</span><b>{companionConnected ? formatBytes(totalLocalStorageUsed) : "Unavailable"}</b></div>
              </div>
              <div className="aimc-card-actions">
                <button className="secondary" onClick={() => setTab("settings")}>
                  {companionConnected ? "Settings" : "Connect"}
                </button>
                <button className="secondary" onClick={() => setTab("installed")}>
                  Manage models
                </button>
                <button
                  className="primary"
                  disabled={busy || !ollamaReady || (!ollamaDefaultModel && !companionModels.length) || activeProviderId === "ollama"}
                  onClick={() => void handleActivateProvider("ollama", ollamaDefaultModel || companionModels[0]?.model_id)}
                >
                  {activeProviderId === "ollama" ? "Active" : "Activate"}
                </button>
              </div>
            </article>

            {/* Card 3: Demo Mode */}
            <article className="panel aimc-provider-card">
              <div className="aimc-card-head">
                <div className="aimc-card-title">
                  <span className="metric-icon green"><ShieldCheck size={17} /></span>
                  <div>
                    <h2>Demo Mode</h2>
                    <small className="muted">Deterministic · zero external dependency</small>
                  </div>
                </div>
                <Badge tone="green">Available</Badge>
              </div>
              <div className="aimc-kv-list">
                <div><span>Dependency</span><b>No external AI required</b></div>
                <div><span>Matching engine</span><b>TF-IDF + canonical skill evidence</b></div>
              </div>
              <div className="aimc-card-actions">
                <button
                  className="primary"
                  disabled={busy || activeProviderId === "demo"}
                  onClick={() => void handleActivateProvider("demo")}
                >
                  {activeProviderId === "demo" ? "Active" : "Activate demo mode"}
                </button>
              </div>
            </article>
          </div>
        </div>
      )}

      {/* TAB 2: MODEL LIBRARY */}
      {tab === "library" && (
        <div className="aimc-stack">
          <section className="panel model-library-controls">
            <div className="panel-heading">
              <div>
                <h2>Model Library</h2>
                <p>Verified cloud and local models. Sizes and hardware specs are never fabricated.</p>
              </div>
              <label className="searchbox">
                <Search size={15} />
                <input
                  aria-label="Search models"
                  placeholder="Search models, families, providers…"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </label>
            </div>
            <div className="model-filters">
              <label>
                Provider
                <select value={providerFilter} onChange={(e) => setProviderFilter(e.target.value)}>
                  <option value="all">All providers</option>
                  <option value="groq">Groq Cloud</option>
                  <option value="ollama">Ollama (Local)</option>
                  <option value="demo">Demo Mode</option>
                  <option value="bundled">Built-in Matching</option>
                  <option value="ocr">OCR</option>
                </select>
              </label>
              <label>
                Category
                <select value={categoryFilter} onChange={(e) => setCategoryFilter(e.target.value)}>
                  <option value="all">All categories</option>
                  <option value="general_purpose">General-purpose</option>
                  <option value="instruction_following">Instruction-following</option>
                  <option value="coding">Coding</option>
                  <option value="lightweight">Lightweight</option>
                  <option value="embedding_model">Embedding</option>
                  <option value="language_model">Language models</option>
                  <option value="matching">Matching baseline</option>
                  <option value="ocr">OCR</option>
                </select>
              </label>
              <label>
                Family
                <select value={familyFilter} onChange={(e) => setFamilyFilter(e.target.value)}>
                  <option value="all">All families</option>
                  {families.map((fam) => (
                    <option key={fam} value={fam}>{fam}</option>
                  ))}
                </select>
              </label>
              <label>
                Compatibility
                <select value={compatFilter} onChange={(e) => setCompatFilter(e.target.value)}>
                  <option value="all">All compatibility</option>
                  <option value="compatible">Compatible</option>
                  <option value="incompatible">Not recommended / Unknown</option>
                </select>
              </label>
            </div>
          </section>

          <div className="model-card-grid">
            {filteredModels.map((model) => {
              const compat = compatibilityMeta(model.compatibility_status || model.hardware_compatibility);
              const incompatible = compat.tone === "red";
              const isOllama = model.install_method === "ollama";
              const isGroq = model.install_method === "cloud_api";
              const activeDl = downloads.find(
                (d) => d.model_id === model.model_id && ["Queued", "Downloading", "Verifying"].includes(d.status),
              );
              return (
                <article className="model-card panel" key={model.model_id}>
                  <div className="model-card-top">
                    <Badge tone={model.is_cloud ? "blue" : "gray"}>{model.provider}</Badge>
                    {model.family && <Badge tone="gray">{model.family}</Badge>}
                    <Badge tone={compat.tone}>{compat.label}</Badge>
                    {model.installed && <Badge tone="green">Installed</Badge>}
                  </div>
                  <div>
                    <h2>{model.name}</h2>
                    <p className="muted">{model.purpose}</p>
                  </div>
                  <div className="aimc-spec-grid">
                    <span>Parameters <b>{model.parameter_count || "Not reported"}</b></span>
                    <span>Size <b>{model.installed_size_bytes || model.size_bytes ? formatBytes(model.installed_size_bytes ?? model.size_bytes) : "Reported by Ollama"}</b></span>
                    <span>Est. RAM <b>{model.minimum_ram_bytes ? `${formatBytes(model.minimum_ram_bytes)}+` : model.is_cloud ? "Cloud" : "Unknown"}</b></span>
                    <span>Context <b>{model.context_length ? `${model.context_length.toLocaleString()}` : "N/A"}</b></span>
                  </div>
                  {activeDl && (
                    <div className="card-download-progress">
                      <progress max={100} value={activeDl.progress_percent ?? undefined} />
                      <small>{activeDl.status} {activeDl.progress_percent != null ? `· ${activeDl.progress_percent}%` : ""}</small>
                    </div>
                  )}
                  <div className="model-card-actions">
                    <button className="secondary" onClick={() => setSelectedModel(model)}>
                      View details
                    </button>
                    {isOllama && !model.installed && (
                      <button
                        className="primary"
                        disabled={busy || !companionConnected || incompatible || Boolean(activeDl)}
                        onClick={() => void handleStartDownload(model)}
                      >
                        <Download size={14} /> {activeDl ? "Downloading…" : "Download"}
                      </button>
                    )}
                    {isOllama && model.installed && (
                      <>
                        <button
                          className="primary"
                          disabled={busy || incompatible}
                          onClick={() => void handleActivateProvider("ollama", model.model_id)}
                        >
                          Select
                        </button>
                        <button
                          className="danger-button"
                          disabled={busy}
                          onClick={() => setPendingDeleteId(model.model_id)}
                        >
                          Delete
                        </button>
                      </>
                    )}
                    {isGroq && (
                      <button
                        className="primary"
                        disabled={busy || !groqProvider?.api_key_configured}
                        onClick={() => void handleActivateProvider("groq", model.remote_model_id || model.model_id)}
                      >
                        Select
                      </button>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
          {!filteredModels.length && <div className="panel empty-inline">No models match the selected filters.</div>}
        </div>
      )}

      {/* TAB 3: DOWNLOADS */}
      {tab === "downloads" && (
        <section className="panel">
          <div className="panel-heading">
            <div>
              <h2>Download Manager</h2>
              <p>Live progress streamed directly from your Windows Local Companion and Ollama pull events.</p>
            </div>
            <button className="secondary" disabled={!companionConnected || busy} onClick={() => void refreshCompanion()}>
              <RefreshCw size={14} /> Refresh
            </button>
          </div>

          {!companionConnected ? (
            <div className="empty-inline">
              <Laptop size={24} />
              <b>Local Companion not connected</b>
              <p>Pair your Windows Local Companion in Provider Settings to initiate and monitor real Ollama downloads.</p>
            </div>
          ) : !downloads.length ? (
            <div className="empty-inline">
              <Download size={24} />
              <b>No downloads yet</b>
              <p>Start a download from the Model Library to monitor real layer progress here.</p>
            </div>
          ) : (
            downloads.map((dl) => {
              const running = ["Not Started", "Queued", "Downloading", "Verifying"].includes(dl.status);
              return (
                <article className="download-task" key={dl.download_id}>
                  <div className="download-task-head">
                    <div>
                      <b>{dl.model_id}</b>
                      <small>{dl.message} · Started {new Date(dl.started_at).toLocaleTimeString()}</small>
                    </div>
                    <Badge
                      tone={
                        dl.status === "Installed"
                          ? "green"
                          : dl.status === "Failed"
                            ? "red"
                            : dl.status === "Cancelled"
                              ? "gray"
                              : "blue"
                      }
                    >
                      {dl.status}
                    </Badge>
                  </div>
                  {(running || dl.progress_percent !== null) && (
                    <progress max={100} value={dl.progress_percent ?? undefined} aria-label={`${dl.model_id} progress`} />
                  )}
                  <div className="download-task-meta">
                    <span>{dl.progress_percent != null ? `${dl.progress_percent}%` : running ? "Waiting for layer totals" : "—"}</span>
                    <span>{formatBytes(dl.downloaded_bytes)} / {formatBytes(dl.total_bytes)}</span>
                    <span>{dl.speed_bytes_per_second != null ? `${formatBytes(dl.speed_bytes_per_second)}/s` : "Speed unavailable"}</span>
                  </div>
                  {dl.error_message && (
                    <div className="alert error" role="alert">{dl.error_message}</div>
                  )}
                  <div className="assistant-actions">
                    {running && (
                      <button className="secondary" disabled={busy} onClick={() => void handleCancelDownload(dl.download_id)}>
                        <XCircle size={14} /> Cancel
                      </button>
                    )}
                    {["Failed", "Cancelled"].includes(dl.status) && (
                      <button
                        className="secondary"
                        disabled={busy}
                        onClick={() => {
                          const entry = mergedCatalog.find((m) => m.model_id === dl.model_id);
                          if (entry) void handleStartDownload(entry);
                        }}
                      >
                        Retry
                      </button>
                    )}
                    <button
                      className="text-button"
                      onClick={() => {
                        const entry = mergedCatalog.find((m) => m.model_id === dl.model_id);
                        if (entry) setSelectedModel(entry);
                      }}
                    >
                      View details
                    </button>
                  </div>
                </article>
              );
            })
          )}
        </section>
      )}

      {/* TAB 4: INSTALLED MODELS */}
      {tab === "installed" && (
        <section className="panel">
          <div className="panel-heading">
            <div>
              <h2>Installed Local Models</h2>
              <p>Models detected directly in your local Ollama instance via the Local Companion.</p>
            </div>
            <button className="secondary" disabled={!companionConnected || busy} onClick={() => void refreshCompanion()}>
              <RefreshCw size={14} /> Refresh models
            </button>
          </div>
          {!companionConnected ? (
            <div className="empty-inline">
              <Server size={24} />
              <b>Connect Local Companion</b>
              <p>Pair your Windows Local Companion in Provider Settings to inspect, activate, test, or delete installed Ollama models.</p>
            </div>
          ) : !companionModels.length ? (
            <div className="empty-inline">
              <Layers size={24} />
              <b>No local Ollama models installed</b>
              <p>Download a Gemma model from the Model Library to run local inference.</p>
            </div>
          ) : (
            <div className="aimc-installed-list">
              {companionModels.map((mod) => {
                const isActive = activeProviderId === "ollama" && activeModelId === mod.model_id;
                const catalogEntry = mergedCatalog.find((m) => m.model_id === mod.model_id);
                return (
                  <article className="active-model-row" key={mod.model_id}>
                    <div>
                      <b>{mod.name}</b>
                      <small>
                        {mod.model_id} · {formatBytes(mod.size_bytes)}
                        {mod.family ? ` · ${mod.family}` : ""}
                        {mod.quantization ? ` · ${mod.quantization}` : ""}
                        {mod.last_used_at ? ` · Last used ${new Date(mod.last_used_at).toLocaleString()}` : ""}
                      </small>
                    </div>
                    <Badge tone={isActive ? "blue" : "green"}>{isActive ? "Active" : mod.status}</Badge>
                    <div className="aimc-action-group">
                      {!isActive ? (
                        <button
                          className="primary"
                          disabled={busy}
                          onClick={() => void handleActivateProvider("ollama", mod.model_id)}
                        >
                          Activate
                        </button>
                      ) : (
                        <button
                          className="secondary"
                          disabled={busy}
                          onClick={() => void handleActivateProvider("demo")}
                        >
                          Deactivate
                        </button>
                      )}
                      <button className="secondary" disabled={busy} onClick={() => void handleTestLocalInference(mod.model_id)}>
                        Test inference
                      </button>
                      {catalogEntry && (
                        <button className="secondary" onClick={() => setSelectedModel(catalogEntry)}>
                          View details
                        </button>
                      )}
                      <button className="danger-button" disabled={busy} onClick={() => setPendingDeleteId(mod.model_id)}>
                        <Trash2 size={14} /> Delete
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
          {inferenceOutput && (
            <div className="playground-result" role="status">
              <h3>Test inference output</h3>
              <pre>{inferenceOutput}</pre>
            </div>
          )}
        </section>
      )}

      {/* TAB 5: PROVIDER SETTINGS */}
      {tab === "settings" && (
        <div className="aimc-settings-grid">
          {/* Groq Cloud Settings */}
          <section className="panel settings-panel">
            <div className="panel-heading">
              <div>
                <h2><KeyRound size={16} /> Groq Cloud Settings</h2>
                <p>Prompts sent to Groq are processed on external cloud infrastructure. API keys are encrypted server-side and never returned in full.</p>
              </div>
              <Badge tone={groqProvider?.status === "connected" ? "green" : groqProvider?.api_key_configured ? "amber" : "gray"}>
                {groqProvider?.status === "connected" ? "Connected" : groqProvider?.api_key_configured ? "Configured" : "Disconnected"}
              </Badge>
            </div>
            <label>
              Groq API key {groqProvider?.api_key_masked ? `(Saved: ${groqProvider.api_key_masked})` : ""}
              <input
                type="password"
                autoComplete="off"
                value={groqApiKeyInput}
                onChange={(e) => setGroqApiKeyInput(e.target.value)}
                placeholder="gsk_..."
              />
            </label>
            <label>
              Selected Groq model
              <select value={groqModelInput} onChange={(e) => setGroqModelInput(e.target.value)}>
                {(groqProvider?.available_models.length
                  ? groqProvider.available_models
                  : ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "gemma2-9b-it"]
                ).map((m) => (
                  <option key={m} value={m}>{m}</option>
                ))}
              </select>
            </label>
            <label>
              Custom endpoint (optional)
              <input
                value={groqBaseUrlInput}
                onChange={(e) => setGroqBaseUrlInput(e.target.value)}
                placeholder="https://api.groq.com/openai/v1"
              />
            </label>
            <div className="settings-actions">
              <button className="primary" disabled={busy} onClick={() => void handleSaveGroq()}>
                Save configuration
              </button>
              <button className="secondary" disabled={busy} onClick={() => void handleTestGroq()}>
                Test connection
              </button>
              <button
                className="secondary"
                disabled={busy || !groqProvider?.api_key_configured}
                onClick={() => void handleActivateProvider("groq")}
              >
                Use Groq Cloud
              </button>
              {groqProvider?.api_key_configured && (
                <button className="danger-button" disabled={busy} onClick={() => void handleRemoveGroq()}>
                  Remove
                </button>
              )}
            </div>
          </section>

          {/* Ollama & Local Companion Settings */}
          <section className="panel settings-panel">
            <div className="panel-heading">
              <div>
                <h2><Settings2 size={16} /> Ollama &amp; Local Companion</h2>
                <p>Local inference stays on your computer. Ollama is never exposed to the public internet.</p>
              </div>
              <Badge tone={ollamaReady ? "green" : companionConnected ? "amber" : "gray"}>
                {ollamaReady ? "Ollama connected" : companionConnected ? "Companion paired" : "Not connected"}
              </Badge>
            </div>
            <label>
              Local Companion address
              <input
                value={companionUrlDraft}
                onChange={(e) => setCompanionUrlDraft(e.target.value)}
                placeholder="http://127.0.0.1:43110"
              />
            </label>
            <label>
              6-digit pairing code (from http://127.0.0.1:43110/)
              <input
                value={pairingCodeInput}
                onChange={(e) => setPairingCodeInput(e.target.value)}
                placeholder="Enter pairing code"
                autoComplete="off"
              />
            </label>
            <div className="settings-actions">
              <button className="primary" disabled={busy || !pairingCodeInput.trim()} onClick={() => void handlePairCompanion()}>
                Connect local runtime
              </button>
              <button className="secondary" disabled={busy || !companionConnected} onClick={() => void refreshCompanion()}>
                Refresh models
              </button>
              {companionConnected && (
                <button className="text-button" onClick={disconnectCompanion}>
                  Disconnect companion
                </button>
              )}
            </div>
            <label>
              Default local model
              <select
                value={ollamaDefaultModel}
                onChange={(e) => setOllamaDefaultModel(e.target.value)}
                disabled={!companionConnected}
              >
                <option value="">Choose an installed model…</option>
                {companionModels.map((m) => (
                  <option key={m.model_id} value={m.model_id}>{m.model_id}</option>
                ))}
              </select>
            </label>
            <label>
              Inference test prompt
              <input value={testPrompt} onChange={(e) => setTestPrompt(e.target.value)} />
            </label>
            <div className="settings-actions">
              <button
                className="secondary"
                disabled={busy || !ollamaReady || !ollamaDefaultModel}
                onClick={() => void handleTestLocalInference(ollamaDefaultModel)}
              >
                Test inference
              </button>
              <button
                className="primary"
                disabled={busy || !ollamaReady || !ollamaDefaultModel}
                onClick={() => void handleActivateProvider("ollama", ollamaDefaultModel)}
              >
                Use Local Ollama
              </button>
            </div>
            {inferenceOutput && (
              <div className="playground-result" role="status">
                <pre>{inferenceOutput}</pre>
              </div>
            )}
          </section>

          {/* Demo Mode Settings */}
          <section className="panel settings-panel">
            <div className="panel-heading">
              <div>
                <h2><Sparkles size={16} /> Demo Mode</h2>
                <p>Deterministic mode with zero cloud or local LLM dependencies. TF-IDF matching remains active regardless of AI provider.</p>
              </div>
              <Badge tone={activeProviderId === "demo" ? "blue" : "green"}>
                {activeProviderId === "demo" ? "Active" : "Available"}
              </Badge>
            </div>
            <div className="settings-actions">
              <button
                className="primary"
                disabled={busy || activeProviderId === "demo"}
                onClick={() => void handleActivateProvider("demo")}
              >
                {activeProviderId === "demo" ? "Demo Mode is active" : "Activate Demo Mode"}
              </button>
            </div>
          </section>
        </div>
      )}

      {/* TAB 6: HARDWARE MONITOR */}
      {tab === "hardware" && (
        <section className="panel">
          <div className="panel-heading">
            <div>
              <h2><Activity size={16} /> Hardware Monitor</h2>
              <p>Detected local system specifications from your Windows Local Companion. RAM requirements in the catalog are marked as estimates.</p>
            </div>
            <Badge tone={companionHardware ? "green" : "amber"}>
              {companionHardware ? "Detected via Local Companion" : "Companion required"}
            </Badge>
          </div>
          {!companionHardware ? (
            <div className="empty-inline">
              <HardDrive size={24} />
              <b>Connect the Windows Local Companion</b>
              <p>In cloud-hosted deployments, hardware specs are detected locally on your machine by the companion rather than on Vercel or the backend server.</p>
            </div>
          ) : (
            <>
              <div className="resource-grid">
                <div className="resource-cell"><span>Operating system (Detected)</span><b>{companionHardware.os_name} {companionHardware.os_release} ({companionHardware.architecture})</b></div>
                <div className="resource-cell"><span>CPU (Detected)</span><b>{companionHardware.cpu_name || "Unavailable"}</b></div>
                <div className="resource-cell"><span>CPU cores (Detected)</span><b>{companionHardware.cpu_cores ?? "Unavailable"}</b></div>
                <div className="resource-cell"><span>System RAM total / free (Detected)</span><b>{formatBytes(companionHardware.ram_total_bytes)} / {formatBytes(companionHardware.ram_available_bytes)}</b></div>
                <div className="resource-cell"><span>Available disk space (Detected)</span><b>{formatBytes(companionHardware.disk_available_bytes)} of {formatBytes(companionHardware.disk_total_bytes)}</b></div>
                <div className="resource-cell"><span>GPU (Detected)</span><b>{companionHardware.gpu_name || "Not detected"}</b></div>
                <div className="resource-cell"><span>GPU memory free / total (Detected)</span><b>{formatBytes(companionHardware.vram_available_bytes)} / {formatBytes(companionHardware.vram_total_bytes)}</b></div>
                <div className="resource-cell"><span>Ollama availability (Detected)</span><b>{companionHardware.ollama_status} {companionHardware.ollama_version ? `(${companionHardware.ollama_version})` : ""}</b></div>
              </div>
              <p className="footnote">{companionHardware.detected_vs_estimated_note}</p>
            </>
          )}
        </section>
      )}

      {selectedModel && (
        <ModelDetailsModal
          model={selectedModel}
          installed={selectedModel.installed}
          isActive={activeModelId === selectedModel.model_id || activeModelId === selectedModel.remote_model_id}
          busy={busy}
          companionConnected={companionConnected}
          onClose={() => setSelectedModel(null)}
          onDownload={() => void handleStartDownload(selectedModel)}
          onActivate={() =>
            void handleActivateProvider(
              selectedModel.provider_id === "groq"
                ? "groq"
                : selectedModel.provider_id === "demo"
                  ? "demo"
                  : "ollama",
              selectedModel.remote_model_id || selectedModel.model_id,
            )
          }
          onRequestDelete={() => setPendingDeleteId(selectedModel.model_id)}
        />
      )}

      {pendingDeleteId && (
        <DeleteConfirmDialog
          modelName={pendingDeleteId}
          busy={busy}
          onConfirm={() => void handleDeleteLocalModel(pendingDeleteId)}
          onCancel={() => setPendingDeleteId(null)}
        />
      )}
    </div>
  );
}

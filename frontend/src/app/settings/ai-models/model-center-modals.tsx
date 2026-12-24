"use client";

import { AlertTriangle, CheckCircle2, Cloud, Cpu, Download, ExternalLink, HardDrive, Trash2, X } from "lucide-react";
import { compatibilityMeta, formatBytes, type UnifiedModelEntry } from "@/lib/ai-models";
import { Badge } from "../../components";

export function ModelDetailsModal({
  model,
  installed,
  isActive,
  busy,
  companionConnected,
  onClose,
  onDownload,
  onActivate,
  onRequestDelete,
}: {
  model: UnifiedModelEntry;
  installed: boolean;
  isActive: boolean;
  busy: boolean;
  companionConnected: boolean;
  onClose: () => void;
  onDownload: () => void;
  onActivate: () => void;
  onRequestDelete: () => void;
}) {
  const compat = compatibilityMeta(model.compatibility_status || model.hardware_compatibility);
  const incompatible = compat.tone === "red";
  const isOllama = model.install_method === "ollama";

  return (
    <div
      className="model-modal-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <section
        className="model-modal panel aimc-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="aimc-model-detail-title"
      >
        <div className="panel-heading">
          <div>
            <p className="eyebrow">MODEL DETAILS · {model.provider.toUpperCase()}</p>
            <h2 id="aimc-model-detail-title">{model.name}</h2>
          </div>
          <button className="icon-button" aria-label="Close model details" onClick={onClose}>
            <X size={18} />
          </button>
        </div>

        <div className="aimc-badge-row">
          <Badge tone={model.is_cloud ? "blue" : "gray"}>
            {model.is_cloud ? "Cloud API" : "Local / Built-in"}
          </Badge>
          <Badge tone={compat.tone}>{compat.label}</Badge>
          {installed && <Badge tone="green">Installed</Badge>}
          {isActive && <Badge tone="blue">Active</Badge>}
        </div>

        {incompatible && (
          <div className="alert error aimc-inline-alert" role="alert">
            <AlertTriangle size={16} />
            <span>
              <b>Hardware warning:</b> {model.hardware_reason} Automatic installation and activation are blocked for incompatible hardware.
            </span>
          </div>
        )}

        <div className="aimc-detail-section">
          <h3>1. Model Overview</h3>
          <p>{model.purpose}</p>
        </div>

        <div className="model-detail-grid">
          <DetailCell label="2. Model family" value={model.family || model.architecture || "Not reported"} />
          <DetailCell label="3. Parameter count" value={model.parameter_count || "Not reported"} />
          <DetailCell label="4. Quantization" value={model.quantization || "Not reported"} />
          <DetailCell
            label="5. Download size"
            value={
              model.installed_size_bytes || model.size_bytes
                ? `${formatBytes(model.installed_size_bytes ?? model.size_bytes)} · ${model.size_source}`
                : model.size_source
            }
          />
          <DetailCell
            label="6. Memory requirements"
            value={
              model.minimum_ram_bytes || model.recommended_ram_bytes
                ? `Min ${formatBytes(model.minimum_ram_bytes)} · Rec ${formatBytes(model.recommended_ram_bytes)} (${model.requirements_confidence})`
                : model.is_cloud
                  ? "Cloud-hosted (no local RAM required)"
                  : `Unavailable (${model.requirements_confidence})`
            }
          />
          <DetailCell
            label="7. Supported runtime"
            value={
              isOllama
                ? "Local Ollama via Windows Companion"
                : model.install_method === "cloud_api"
                  ? "Groq Cloud API"
                  : model.install_method
            }
          />
          <DetailCell
            label="8. Context length"
            value={
              model.context_length
                ? `${model.context_length.toLocaleString()} tokens (${model.context_source})`
                : model.context_source
            }
          />
          <DetailCell
            label="9. Compatibility information"
            value={`${compat.label} · ${model.hardware_reason}`}
          />
        </div>

        <div className="aimc-detail-section">
          <h3>10. Installation instructions</h3>
          {isOllama ? (
            <p className="muted">
              Ensure Ollama is running on your computer and the Windows Local Companion is paired in Provider Settings, then click <b>Download</b>. No terminal commands are required for normal management.
            </p>
          ) : model.install_method === "cloud_api" ? (
            <p className="muted">
              No local download is required. Save a Groq API key in Provider Settings → Groq Cloud, test connectivity, and activate this model. Prompts are sent to Groq Cloud infrastructure.
            </p>
          ) : (
            <p className="muted">Built into ResumeAI. No separate installation is required.</p>
          )}
        </div>

        <div className="assistant-actions">
          <div className="aimc-action-group">
            {model.documentation_url && (
              <a className="secondary" href={model.documentation_url} target="_blank" rel="noreferrer">
                Docs <ExternalLink size={13} />
              </a>
            )}
            {model.license_url && (
              <a className="secondary" href={model.license_url} target="_blank" rel="noreferrer">
                License <ExternalLink size={13} />
              </a>
            )}
          </div>
          <div className="aimc-action-group">
            {isOllama && !installed && (
              <button
                className="primary"
                disabled={busy || !companionConnected || incompatible}
                onClick={onDownload}
                title={
                  !companionConnected
                    ? "Connect the Windows Local Companion first"
                    : incompatible
                      ? "Blocked due to hardware/disk incompatibility"
                      : "Download model via Local Companion"
                }
              >
                <Download size={14} /> Download
              </button>
            )}
            {(installed || model.install_method === "cloud_api" || model.provider_id === "demo") && !isActive && (
              <button className="primary" disabled={busy || incompatible} onClick={onActivate}>
                {model.is_cloud ? <Cloud size={14} /> : <CheckCircle2 size={14} />} Activate
              </button>
            )}
            {isOllama && installed && (
              <button className="danger-button" disabled={busy} onClick={onRequestDelete}>
                <Trash2 size={14} /> Delete
              </button>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}

export function DeleteConfirmDialog({
  modelName,
  busy,
  onConfirm,
  onCancel,
}: {
  modelName: string;
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <div
      className="model-modal-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onCancel();
      }}
    >
      <section
        className="model-modal panel aimc-confirm-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="aimc-delete-title"
      >
        <div className="panel-heading">
          <div>
            <p className="eyebrow">CONFIRM MODEL REMOVAL</p>
            <h2 id="aimc-delete-title">Delete {modelName}?</h2>
          </div>
          <button className="icon-button" aria-label="Cancel deletion" onClick={onCancel}>
            <X size={18} />
          </button>
        </div>
        <p className="muted">
          This permanently removes <b>{modelName}</b> from your local Ollama model store to free disk space. You can re-download it later from the Model Library.
        </p>
        <div className="modal-actions">
          <button className="secondary" disabled={busy} onClick={onCancel}>
            Cancel
          </button>
          <button className="danger-button" disabled={busy} onClick={onConfirm}>
            <Trash2 size={14} /> {busy ? "Deleting…" : "Confirm delete"}
          </button>
        </div>
      </section>
    </div>
  );
}

function DetailCell({ label, value }: { label: string; value: string }) {
  return (
    <div className="model-detail-cell">
      <span>{label}</span>
      <b>{value}</b>
    </div>
  );
}

export function ProviderModeIcon({ isCloud }: { isCloud: boolean }) {
  return isCloud ? <Cloud size={15} /> : <Cpu size={15} />;
}

export function StorageIcon() {
  return <HardDrive size={15} />;
}

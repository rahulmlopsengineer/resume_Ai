"use client";

import { useState } from "react";
import { PageHeader, useAuth } from "../components";
import { normalizeApiBase } from "@/lib/api";
import Link from "next/link";

const advancedTools = [
  ["Matching intelligence", "/matching", "Inspect matching signals and evidence."],
  ["Analysis history", "/matching/history", "Review prior versioned analysis runs."],
  ["Candidate comparison", "/comparison", "Compare documented evidence side by side."],
  ["Skill analytics", "/analytics/skills", "Explore skills found in the resume corpus."],
  ["Evaluation", "/evaluation", "Inspect synthetic benchmark results and limits."],
  ["Resume data model", "/cdm", "Explore the versioned resume data model."],
  ["AI Model Center", "/settings/ai-models", "Manage Groq Cloud, Local Gemma, Demo Mode, downloads, and hardware."],
  ["Legacy model management", "/model-management", "Advanced OCR and feature-level local model tools."],
  ["Hardware monitor", "/system/hardware", "Review local resource information."],
  ["Resume batches", "/batches", "Review uploaded files and processing state."],
];

export default function SettingsClient() {
  const { base, setBase, logout } = useAuth();
  const [value, setValue] = useState(base);
  const [saved, setSaved] = useState(false);

  return (
    <>
      <PageHeader eyebrow="PREFERENCES" title="Settings" description="Configure your ResumeAI workspace." />
      <nav className="settings-tabs" aria-label="Settings sections">
        <a href="#general">General</a><a href="#ai-models">AI models</a><a href="#hardware">Hardware</a>
        <a href="#data-privacy">Data &amp; Privacy</a><a href="#advanced-tools">Advanced tools</a><a href="#diagnostics">Diagnostics</a>
      </nav>
      <section id="general" className="panel settings-panel">
        <h2>API connection</h2>
        <p className="muted">API credentials remain in memory for this tab session and are not written to browser storage.</p>
        <label>API base URL<input value={value} onChange={(event) => { setValue(event.target.value); setSaved(false); }} placeholder="http://127.0.0.1:8000/api/v1" /></label>
        <div className="settings-actions">
          <button className="primary" onClick={() => { const normalizedBase = normalizeApiBase(value); setValue(normalizedBase); setBase(normalizedBase); setSaved(true); }}>Save connection</button>
          <button className="secondary" onClick={logout}>Clear API token</button>
          {saved && <span className="success-text">Connection updated.</span>}
        </div>
      </section>
      <section id="ai-models" className="panel settings-panel">
        <h2>AI Model Center</h2><p className="muted">Configure Groq Cloud, Local Gemma via the Windows Local Companion, Demo Mode, model downloads, and hardware checks.</p>
        <div className="settings-actions">
          <Link className="primary" href="/settings/ai-models">Open AI Model Center →</Link>
          <Link className="secondary" href="/model-management">Legacy model &amp; OCR tools</Link>
        </div>
      </section>
      <section id="hardware" className="panel settings-panel">
        <h2>Hardware</h2><p className="muted">Review available local system resources before using local models.</p>
        <Link className="secondary" href="/system/hardware">Open hardware monitor →</Link>
      </section>
      <section id="data-privacy" className="panel settings-panel">
        <h2>Data &amp; Privacy</h2><p className="muted">Resume and candidate data are handled by your configured ResumeAI backend. Review uploaded data and available controls in the existing batch workspace.</p>
        <Link className="secondary" href="/batches">Review resume batches →</Link>
      </section>
      <section id="advanced-tools" className="panel settings-panel">
        <h2>Advanced tools</h2><p className="muted">Optional areas for evaluation and deeper system review.</p>
        <div className="advanced-tools-list">{advancedTools.map(([label, href, description]) => <Link className="advanced-tool-link" key={href} href={href}><span><b>{label}</b><small>{description}</small></span><span aria-hidden="true">→</span></Link>)}</div>
      </section>
      <section id="diagnostics" className="panel settings-panel">
        <h2>Diagnostics</h2><p className="muted">Check model availability and processing status with the existing system tools.</p>
        <div className="settings-shortcuts"><Link href="/model-management">Model health</Link><Link href="/batches">Processing status</Link><Link href="/evaluation">Evaluation report</Link></div>
      </section>
    </>
  );
}

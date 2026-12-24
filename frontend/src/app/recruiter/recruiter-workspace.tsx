"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { apiRequest, type JobListItem } from "@/lib/api";
import { fetchActiveProvider, type ActiveProviderSummary } from "@/lib/ai-models";
import { runCompanionInference } from "@/lib/companion";
import { PageHeader, useAuth } from "../components";

type ChatMessage = { id: string; role: "user" | "assistant"; content: string; metadata: Record<string, unknown>; created_at: string };
type Requirement = { text: string; kind: "required" | "preferred"; importance: number };
type Draft = { id: string; type: "create_job" | "update_job"; job_id?: string; title: string; description: string; requirements: Requirement[]; assumptions: string[]; changed_fields?: string[] };
type ChatSession = { id: string; title: string; active_job_id: string | null; pending_action: Draft | null; messages: ChatMessage[] };
type SessionList = { items: Array<{ id: string; title: string; active_job_id: string | null; updated_at: string }> };

const COMMAND_PATTERN = /\b(create|new|draft|open|run|start|calculate|update|edit|change|show|get|view|details|list|candidate|applicant|resume|upload|ingest|model|ollama|system|runtime|use|switch|set)\b/i;

export default function RecruiterWorkspace() {
  const { base, token, companionUrl, companionToken } = useAuth();
  const [sessions, setSessions] = useState<SessionList["items"]>([]);
  const [current, setCurrent] = useState<ChatSession | null>(null);
  const [jobs, setJobs] = useState<JobListItem[]>([]);
  const [activeProvider, setActiveProvider] = useState<ActiveProviderSummary | null>(null);
  const [text, setText] = useState("");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const selectedSession = useRef<string | undefined>(undefined);

  const load = useCallback(async (sessionId?: string) => {
    setLoading(true); setError("");
    try {
      const [list, jobList, providerSummary] = await Promise.all([
        apiRequest<SessionList>(base, token, "/recruiter-chat/sessions"),
        apiRequest<{ items: JobListItem[] }>(base, token, "/jobs?limit=100"),
        fetchActiveProvider(base, token).catch(() => null),
      ]);
      setSessions(list.items); setJobs(jobList.items); setActiveProvider(providerSummary);
      const selected = sessionId || selectedSession.current || list.items[0]?.id;
      if (selected) { selectedSession.current = selected; setCurrent(await apiRequest<ChatSession>(base, token, `/recruiter-chat/sessions/${selected}`)); }
      else { const created = await apiRequest<ChatSession>(base, token, "/recruiter-chat/sessions", { method: "POST", body: "{}" }); selectedSession.current = created.id; setCurrent(created); }
    } catch (err) { setError(err instanceof Error ? err.message : "Could not load the recruiter workspace."); }
    finally { setLoading(false); }
  }, [base, token]);

  useEffect(() => { const timer = window.setTimeout(() => { void load(); }, 0); return () => window.clearTimeout(timer); }, [load]);

  async function createSession() {
    setError("");
    try { const created = await apiRequest<ChatSession>(base, token, "/recruiter-chat/sessions", { method: "POST", body: "{}" }); selectedSession.current = created.id; setCurrent(created); setSessions(items => [{ id: created.id, title: created.title, active_job_id: null, updated_at: new Date().toISOString() }, ...items]); setNotice(""); }
    catch (err) { setError(err instanceof Error ? err.message : "Could not start a conversation."); }
  }

  async function send(event: FormEvent) {
    event.preventDefault(); if (!current || !text.trim() || sending) return;
    const content = text.trim(); setText(""); setSending(true); setError("");
    try {
      let clientInference: { provider_id: string; model_id: string; content: string } | undefined;
      if (
        activeProvider?.provider_id === "ollama" &&
        activeProvider.deployment_mode === "cloud" &&
        companionToken &&
        !COMMAND_PATTERN.test(content)
      ) {
        const localRes = await runCompanionInference(companionUrl, companionToken, {
          model_id: activeProvider.model_id || undefined,
          prompt: content,
        });
        clientInference = {
          provider_id: "ollama",
          model_id: localRes.model_id,
          content: localRes.content,
        };
      }
      const updated = await apiRequest<ChatSession>(base, token, `/recruiter-chat/sessions/${current.id}/messages`, {
        method: "POST",
        body: JSON.stringify({ content, ...(clientInference ? { client_inference: clientInference } : {}) }),
      });
      setCurrent(updated);
      setSessions(items => items.map(item => item.id === updated.id ? { ...item, title: updated.title, active_job_id: updated.active_job_id, updated_at: new Date().toISOString() } : item));
      setNotice("");
    }
    catch (err) { setText(content); setError(err instanceof Error ? err.message : "Message could not be sent."); }
    finally { setSending(false); }
  }

  async function saveDraft(patch: Partial<Pick<Draft, "title" | "description" | "requirements">>) {
    if (!current) return;
    try { const updated = await apiRequest<ChatSession>(base, token, `/recruiter-chat/sessions/${current.id}/draft`, { method: "PATCH", body: JSON.stringify(patch) }); setCurrent(updated); setError(""); }
    catch (err) { setError(err instanceof Error ? err.message : "Draft could not be saved."); }
  }

  async function confirmDraft(edits: Partial<Pick<Draft, "title" | "description" | "requirements">>) {
    if (!current?.pending_action) return;
    setSending(true); setError("");
    try { const savedDraft = await apiRequest<ChatSession>(base, token, `/recruiter-chat/sessions/${current.id}/draft`, { method: "PATCH", body: JSON.stringify(edits) }); setCurrent(savedDraft); const result = await apiRequest<{ job: { id: string; title: string }; session: ChatSession }>(base, token, `/recruiter-chat/sessions/${current.id}/confirm`, { method: "POST", body: JSON.stringify({ action_id: savedDraft.pending_action?.id }) }); setCurrent(result.session); setNotice(`“${result.job.title}” was saved and is ready in Jobs.`); setJobs(await apiRequest<{ items: JobListItem[] }>(base, token, "/jobs?limit=100").then(v => v.items)); }
    catch (err) { setError(err instanceof Error ? err.message : "The job could not be saved."); }
    finally { setSending(false); }
  }

  async function cancelDraft() {
    if (!current?.pending_action) return;
    try { setCurrent(await apiRequest<ChatSession>(base, token, `/recruiter-chat/sessions/${current.id}/cancel`, { method: "POST", body: JSON.stringify({ action_id: current.pending_action.id }) })); setNotice("Draft discarded. No job was saved."); }
    catch (err) { setError(err instanceof Error ? err.message : "Draft could not be discarded."); }
  }

  async function chooseJob(jobId: string) {
    if (!current) return;
    try { const updated = await apiRequest<ChatSession>(base, token, `/recruiter-chat/sessions/${current.id}/messages`, { method: "POST", body: JSON.stringify({ content: "Use this job as the conversation context.", job_id: jobId }) }); setCurrent(updated); setNotice("Conversation context updated."); }
    catch (err) { setError(err instanceof Error ? err.message : "Could not set job context."); }
  }

  const draft = current?.pending_action;
  return <div className="recruiter-page">
    <PageHeader eyebrow="AI RECRUITER · HUMAN APPROVAL" title="Build your next role, together." description="Describe what your team needs. ResumeAI prepares a transparent job draft for you to review before saving." action={<button className="primary" onClick={() => void createSession()}>＋ New conversation</button>} />
    {error && <div className="alert error" role="alert">{error}</div>}{notice && <div className="alert success" role="status">{notice}</div>}
    <div className="recruiter-layout">
      <aside className="chat-rail card"><div className="rail-heading"><div><span className="eyebrow">CONVERSATIONS</span><h2>Your workspace</h2></div><button className="icon-button" title="New conversation" aria-label="New conversation" onClick={() => void createSession()}>＋</button></div>
        {loading ? <p className="muted">Loading conversations…</p> : sessions.length ? <div className="session-list">{sessions.map(item => <button key={item.id} className={`session-item ${current?.id === item.id ? "selected" : ""}`} onClick={() => void load(item.id)}><span className="session-symbol">✳</span><span><b>{item.title || "New conversation"}</b><small>{item.active_job_id ? "Job context set" : "No active job"}</small></span></button>)}</div> : <p className="muted">Your conversations will appear here.</p>}
        <div className="rail-context"><label htmlFor="job-context">Active job context</label><select id="job-context" value={current?.active_job_id || ""} onChange={event => void chooseJob(event.target.value)} disabled={!current}><option value="">Choose a job…</option>{jobs.map(job => <option key={job.id} value={job.id}>{job.title}</option>)}</select><small>Used for job specific questions and candidate counts.</small></div>
        <div className="rail-help"><span>◎</span><p><b>Evidence first · Data boundary</b><small>{activeProvider?.provider_id === "groq" ? "Prompts go to Groq Cloud. Resume documents stay on the ResumeAI server and never go to Groq." : activeProvider?.provider_id === "ollama" ? "Prompts run locally via Windows Local Companion & Ollama. Matching uses TF-IDF evidence." : "Demo Mode runs deterministically without Groq or Ollama. Matching uses TF-IDF evidence."}</small></p></div>
      </aside>
      <section className="chat-panel card" aria-label="AI recruiter conversation">
        <div className="chat-heading"><div className="assistant-avatar">✳</div><div><h2>ResumeAI Recruiter</h2><p><span className="online-dot"/> Ready to help · job actions require your approval</p></div><Link href="/settings/ai-models" className="secure-tag" title="Configure AI provider in Settings → AI Models">AI Provider: {activeProvider?.provider_label || "Demo Mode"}{activeProvider?.is_cloud ? " · External Cloud" : ""}</Link></div>
        <div className="chat-messages" aria-live="polite">
          {loading ? <div className="chat-loading"><span className="spinner"/> Loading your conversation…</div> : current?.messages.length ? current.messages.map(message => <article key={message.id} className={`chat-message ${message.role}`}><div className="message-avatar">{message.role === "assistant" ? "✳" : "R"}</div><div className="message-body"><div className="message-meta">{message.role === "assistant" ? "ResumeAI Recruiter" : "You"}{typeof message.metadata.provider_label === "string" && <span className="provider-pill">{message.metadata.provider_label}</span>}{!message.metadata.provider_label && message.metadata.provider === "ollama" && <span className="provider-pill">Local Ollama</span>}<time>{new Date(message.created_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</time></div><p>{message.content}</p></div></article>) : <div className="welcome-card"><div className="welcome-icon">✳</div><span className="eyebrow">YOUR RECRUITING COPILOT</span><h3>What role are we building?</h3><p>Start with a title, a few responsibilities, or the skills you need. I’ll shape it into an editable draft.</p><div className="prompt-chips"><button onClick={() => setText("Create a job for a Senior Python Engineer with Python and PostgreSQL")}>Senior Python Engineer</button><button onClick={() => setText("Show me my jobs")}>Show my jobs</button><button onClick={() => setText("How many candidates are in this job?")}>Candidate count</button></div></div>}
          {draft && <DraftCard key={draft.id} draft={draft} busy={sending} onSave={saveDraft} onConfirm={patch => void confirmDraft(patch)} onCancel={() => void cancelDraft()} />}
        </div>
        <form className="chat-composer" onSubmit={send}><div className="composer-frame"><textarea aria-label="Message the AI recruiter" rows={2} maxLength={4000} placeholder="Describe the role, ask about a job, or explore your workspace…" value={text} onChange={event => setText(event.target.value)} onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} /><button className="send-button" type="submit" aria-label="Send message" disabled={!text.trim() || sending}>{sending ? <span className="spinner"/> : "↑"}</button></div><div className="composer-foot"><span>Enter to send · Shift + Enter for a new line</span><span>{text.length}/4000</span></div></form>
      </section>
    </div>
    <div className="recruiter-footer"><span>Built for thoughtful, evidence based hiring.</span><Link href="/jobs">View all jobs →</Link></div>
  </div>;
}

function DraftCard({ draft, busy, onSave, onConfirm, onCancel }: { draft: Draft; busy: boolean; onSave: (patch: Partial<Pick<Draft, "title" | "description" | "requirements">>) => Promise<void>; onConfirm: (patch: Partial<Pick<Draft, "title" | "description" | "requirements">>) => void; onCancel: () => void }) {
  const [title, setTitle] = useState(draft.title);
  const [description, setDescription] = useState(draft.description);
  const [requirements, setRequirements] = useState(draft.requirements);
  return <section className="job-draft" aria-label="Pending job draft"><div className="draft-heading"><div><span className="draft-icon">▤</span><div><span className="eyebrow">{draft.type === "create_job" ? "JOB DRAFT · NOT SAVED" : "JOB UPDATE · NOT SAVED"}</span><h3>{draft.type === "create_job" ? "Review before creating" : "Review before updating"}</h3></div></div><span className="draft-status">Needs your approval</span></div>
    <label>Job title<input value={title} maxLength={200} onChange={e => setTitle(e.target.value)} onBlur={() => void onSave({ title })} /></label>
    <label>Role description<textarea rows={4} maxLength={20000} value={description} onChange={e => setDescription(e.target.value)} onBlur={() => void onSave({ description })} /></label>
    <div className="requirements-heading"><label>Detected skill requirements</label><span>Editable · defaulted to required</span></div>
    {requirements.length ? <div className="requirement-list">{requirements.map((req, i) => <div className="requirement-row" key={`${req.text}-${i}`}><input aria-label={`Skill ${i + 1}`} value={req.text} onChange={e => setRequirements(list => list.map((item, index) => index === i ? { ...item, text: e.target.value } : item))} onBlur={() => void onSave({ requirements })} /><select aria-label={`Requirement type ${i + 1}`} value={req.kind} onChange={e => { const next = requirements.map((item, index) => index === i ? { ...item, kind: e.target.value as Requirement["kind"] } : item); setRequirements(next); void onSave({ requirements: next }); }}><option value="required">Required</option><option value="preferred">Preferred</option></select><button className="icon-button remove-requirement" aria-label={`Remove ${req.text}`} onClick={() => { const next = requirements.filter((_, index) => index !== i); setRequirements(next); void onSave({ requirements: next }); }}>×</button></div>)}</div> : <p className="draft-empty">No taxonomy skills detected. Add job requirements below in the description or continue without structured requirements.</p>}
    {draft.assumptions.map(note => <p className="draft-assumption" key={note}>ⓘ {note}</p>)}
    <div className="draft-actions"><button className="secondary" onClick={() => void onCancel()} disabled={busy}>Discard</button><button className="primary" onClick={() => onConfirm({ title, description, requirements })} disabled={busy || !title.trim() || !description.trim()}>{busy ? "Saving…" : draft.type === "create_job" ? "Confirm and create job" : "Confirm and save update"}<span>→</span></button></div>
    <p className="draft-footnote">{draft.type === "create_job" ? "This action creates a job in your recruiter workspace. You can edit the role later." : "This change updates the existing job after your confirmation."}</p>
  </section>;
}

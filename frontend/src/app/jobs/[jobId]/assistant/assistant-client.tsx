"use client";

import Link from "next/link";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useAuth, PageHeader, Badge } from "../../../components";
import { apiBlob, apiRequest } from "@/lib/api";
import { fetchActiveProvider, type ActiveProviderSummary } from "@/lib/ai-models";
import { formatDate, humanize } from "@/lib/utils";

type Sort = { field: string; direction: "asc" | "desc" };
type Filters = {
  job_id: string;
  required_skills: string[];
  preferred_skills: string[];
  excluded_skills: string[];
  unresolved_terms: string[];
  experience_conditions: { minimum_years: number | null; internship_required: boolean | null; internship_preferred?: boolean | null };
  education_conditions: string[];
  certification_conditions: string[];
  project_conditions: string[];
  evidence_conditions: string[];
  sorting: Sort[];
  clarification_questions: string[];
  manual_review_notes: string[];
  filters_version: string;
};
type ChatTurn = { role: "user" | "assistant"; content: string };
type Candidate = { candidate_id: string; candidate_ref: string; display_name: string | null; application_id: string; review_status: string; resume_id: string; duplicate_of_resume_id?: string | null; skills_detected: string[]; review_group: string; analysis: null | { required_skill_coverage: number | null; preferred_skill_coverage: number | null; lexical_similarity: number | null; matched_requirements: Array<Record<string, unknown>>; unresolved_requirements: Array<Record<string, unknown>>; skill_evidence: Record<string, Array<Record<string, unknown>>>; created_at: string } };
type CandidatePage = { items: Candidate[]; total: number; limit: number; offset: number; analysis_run_id: string | null };

export default function RecruiterAssistant({ jobId }: { jobId: string }) {
  const { base, token } = useAuth();
  const [jobTitle, setJobTitle] = useState("Job workspace");
  const [message, setMessage] = useState("");
  const [history, setHistory] = useState<ChatTurn[]>([]);
  const [filters, setFilters] = useState<Filters | null>(null);
  const [provider, setProvider] = useState("");
  const [ready, setReady] = useState(false);
  const [runId, setRunId] = useState("");
  const [results, setResults] = useState<CandidatePage | null>(null);
  const [offset, setOffset] = useState(0);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [activeProvider, setActiveProvider] = useState<ActiveProviderSummary | null>(null);

  useEffect(() => {
    let active = true;
    void Promise.all([
      apiRequest<{ title: string }>(base, token, `/jobs/${jobId}`),
      fetchActiveProvider(base, token).catch(() => null),
    ]).then(([job, prov]) => {
      if (active) {
        setJobTitle(job.title);
        setActiveProvider(prov);
      }
    }).catch((e) => { if (active) setError(e instanceof Error ? e.message : "Could not load the job."); });
    return () => { active = false; };
  }, [base, token, jobId]);

  const loadPage = useCallback(async (pageOffset: number, search: string) => {
    if (!filters || !runId) return;
    const params = new URLSearchParams({ limit: "25", offset: String(pageOffset), analysis_run_id: runId });
    if (search) params.set("q", search);
    filters.required_skills.forEach((skill) => params.append("skill", skill));
    filters.excluded_skills.forEach((skill) => params.append("exclude_skill", skill));
    filters.evidence_conditions.forEach((section) => params.append("section_required", section));
    if (filters.experience_conditions.internship_required) params.set("internship_required", "true");
    const sorting = filters.sorting.length ? filters.sorting : [
      { field: "required_skill_coverage", direction: "desc" as const },
      { field: "preferred_skill_coverage", direction: "desc" as const },
      { field: "tfidf_similarity", direction: "desc" as const },
    ];
    sorting.forEach((item) => params.append("sort", `${sortToApi(item.field)}:${item.direction}`));
    const page = await apiRequest<CandidatePage>(base, token, `/jobs/${jobId}/candidates?${params}`);
    setResults(page);
    setSelected([]);
  }, [base, token, jobId, filters, runId]);

  async function sendMessage(event: FormEvent) {
    event.preventDefault();
    const request = message.trim();
    if (!request || loading) return;
    setLoading(true); setError(""); setNotice("");
    const nextHistory = [...history, { role: "user" as const, content: request }];
    try {
      const draft = await apiRequest<{ filters: Filters; provider: string; prompt_version: string; ready_to_apply: boolean }>(base, token, `/jobs/${jobId}/conversational-filters/interpret`, {
        method: "POST", body: JSON.stringify({ message: request, history, current_filters: filters }),
      });
      setFilters(draft.filters); setProvider(draft.provider); setReady(draft.ready_to_apply); setRunId(""); setResults(null); setOffset(0);
      const assistantText = draft.filters.clarification_questions.length
        ? draft.filters.clarification_questions.join(" ")
        : "I prepared a criteria draft. Review the criteria and choose Apply filters to run the evidence matcher.";
      setHistory([...nextHistory, { role: "assistant", content: assistantText }]);
      setMessage("");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not interpret those criteria."); }
    finally { setLoading(false); }
  }

  async function applyFilters() {
    if (!filters || !ready || loading) return;
    const summary = [
      filters.required_skills.length ? `Required: ${filters.required_skills.join(", ")}` : "No required skills",
      filters.preferred_skills.length ? `Preferred: ${filters.preferred_skills.join(", ")}` : "No preferred skills",
      filters.excluded_skills.length ? `Exclude explicit mentions: ${filters.excluded_skills.join(", ")}` : "No exclusions",
      filters.experience_conditions.internship_required ? "Require a detected internship section" : "Internship is not a hard filter",
      ...filters.education_conditions.map((condition) => `Manual education review: ${condition}`),
      ...filters.certification_conditions.map((condition) => `Manual certification review: ${condition}`),
      ...filters.project_conditions.map((condition) => `Manual project review: ${condition}`),
      ...filters.manual_review_notes,
    ].join("\n");
    if (!window.confirm(`Run evidence matching with these filters?\n\n${summary}\n\nThis only filters documented evidence and does not shortlist or reject anyone.`)) return;
    setLoading(true); setError(""); setNotice("");
    try {
      const applied = await apiRequest<{ run_id: string; analyzed_count: number; results: CandidatePage }>(base, token, `/jobs/${jobId}/conversational-filters/apply`, { method: "POST", body: JSON.stringify(filters) });
      setRunId(applied.run_id); setResults(applied.results); setOffset(0);
      setNotice(`Analysis run saved for ${applied.analyzed_count} processed resumes. Results are evidence signals for manual review.`);
    } catch (e) { setError(e instanceof Error ? e.message : "Could not apply the reviewed criteria."); }
    finally { setLoading(false); }
  }

  async function search(event: FormEvent) {
    event.preventDefault(); setOffset(0); setError("");
    try { await loadPage(0, query.trim()); } catch (e) { setError(e instanceof Error ? e.message : "Search failed."); }
  }

  async function changePage(nextOffset: number) {
    setOffset(nextOffset); setError("");
    try { await loadPage(nextOffset, query.trim()); } catch (e) { setError(e instanceof Error ? e.message : "Could not load this page."); }
  }

  async function updateStatus(candidate: Candidate, status: string) {
    setError("");
    try {
      await apiRequest(base, token, `/applications/${candidate.application_id}/review-status`, { method: "PATCH", body: JSON.stringify({ review_status: status }) });
      await loadPage(offset, query.trim()); setNotice("Manual review status updated.");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not update the status."); }
  }

  async function exportSelected() {
    if (!selected.length) return;
    try {
      const params = new URLSearchParams(); if (runId) params.set("analysis_run_id", runId);
      selected.forEach((id) => params.append("application_ids", id));
      const blob = await apiBlob(base, token, `/jobs/${jobId}/exports/candidates.csv?${params}`);
      downloadBlob(blob, "resumeai-selected-candidates.csv");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not export selected results."); }
  }

  function clearFilters() {
    if (results && !window.confirm("Clear the current criteria and results? Saved analysis history will remain available in the job workspace.")) return;
    setFilters(null); setHistory([]); setProvider(""); setReady(false); setRunId(""); setResults(null);
    setOffset(0); setQuery(""); setSelected([]); setCompareIds([]); setNotice("Current conversational filters were cleared."); setError("");
  }

  const rows = results?.items || [];
  return <>
    <div className="breadcrumbs"><Link href={`/jobs/${jobId}`}>{jobTitle}</Link><span>›</span>Candidate discovery assistant</div>
    <PageHeader eyebrow="EVIDENCE-BASED SEARCH" title="Describe the candidates you need" description="Recruiter requests become a reviewable filter draft. Resume documents are not sent to the language model." action={<Link className="secondary" href={`/jobs/${jobId}`}>← Job workspace</Link>} />
    {error && <div className="alert error" role="alert">{error}</div>}{notice && <div className="alert success" role="status">{notice}</div>}
    <div className="workspace-grid">
      <section className="panel">
        <div className="panel-heading"><div><h2>Recruiter conversation</h2><p>Add or update criteria using supported skills and documented resume sections.</p></div><Badge tone={activeProvider?.is_cloud ? "amber" : "blue"}>AI Provider: {provider ? humanize(provider) : (activeProvider?.provider_label || "Demo Mode")}{activeProvider?.is_cloud ? " · Cloud" : ""}</Badge></div>
        <div className="chat-history" aria-live="polite">{history.length ? history.map((turn, index) => <article className={`chat-message ${turn.role}`} key={`${index}-${turn.role}`}><b>{turn.role === "user" ? "You" : "ResumeAI · filter interpreter"}</b><p>{turn.content}</p></article>) : <div className="empty-inline"><b>Start with a job-related request</b><p>For example: “Find Python and machine learning candidates, preferably with an internship, and sort by required skill coverage.”</p></div>}</div>
        <form className="note-form" onSubmit={sendMessage}><label htmlFor="recruiter-request">Your request or follow-up</label><textarea id="recruiter-request" rows={3} maxLength={2000} value={message} onChange={(event) => setMessage(event.target.value)} placeholder={filters ? "Update these criteria, for example: Also include PyTorch…" : "Describe skills or evidence to find…"}/><div className="assistant-actions"><small>{message.length}/2000</small><button className="primary" type="submit" disabled={!message.trim() || loading}>{loading ? "Working…" : "Interpret request →"}</button></div></form>
      </section>
      <section className="panel">
        <div className="panel-heading"><div><h2>{runId ? "Applied filter summary" : "Review filter criteria"}</h2><p>{runId ? "These criteria produced the visible versioned analysis run." : "Nothing runs until you review and apply this draft."}</p></div><div className="assistant-panel-actions"><Badge tone={runId || ready ? "green" : "amber"}>{runId ? "Applied" : ready ? "Ready for confirmation" : "Needs review"}</Badge>{filters && <button className="text-button" onClick={clearFilters}>Clear filters</button>}</div></div>
        {filters ? <>
          <div className="filter-summary">
            <FilterGroup title="Required skills" values={filters.required_skills}/><FilterGroup title="Preferred skills" values={filters.preferred_skills}/><FilterGroup title="Must not mention" values={filters.excluded_skills}/>
            <div><b>Experience conditions</b><p>{filters.experience_conditions.internship_required ? "Requires a detected internships section" : filters.experience_conditions.internship_preferred ? "Internship evidence sorts higher; it is not a hard filter" : "No internship filter"}{filters.experience_conditions.minimum_years !== null ? ` · ${filters.experience_conditions.minimum_years} years (manual review only)` : ""}</p></div>
            <FilterGroup title="Sorting order" values={filters.sorting.map((item) => `${humanize(item.field)} · ${item.direction}`)}/>
            <FilterGroup title="Required documented sections" values={filters.evidence_conditions.map(humanize)}/>
            <FilterGroup title="Manual education review" values={filters.education_conditions}/>
            <FilterGroup title="Manual certification review" values={filters.certification_conditions}/>
            <FilterGroup title="Manual project review" values={filters.project_conditions}/>
            <FilterGroup title="Unresolved terms" values={filters.unresolved_terms}/>
          </div>
          {!!filters.clarification_questions.length && <div className="alert">{filters.clarification_questions.map((question) => <p key={question}>{question}</p>)}</div>}
          {!!filters.manual_review_notes.length && <div className="alert">{filters.manual_review_notes.map((note) => <p key={note}>{note}</p>)}</div>}
          {(filters.education_conditions.length > 0 || filters.certification_conditions.length > 0 || filters.project_conditions.length > 0) && <div className="alert">These content or relevance conditions need manual resume review and will not automatically exclude candidates.</div>}
          {!!filters.evidence_conditions.length && <div className="alert">Section filters confirm that source text was extracted under a named heading. They do not validate experience duration, skill proficiency, education equivalence, certification validity, or project relevance.</div>}
          <div className="assistant-actions"><small>Prompt {history.length ? "v1 ·" : ""} {filters.filters_version} · taxonomy-aware filters</small><button className="primary" onClick={applyFilters} disabled={!ready || loading}>{loading ? "Applying…" : "Review and apply filters"}</button></div>
        </> : <div className="empty-inline">Send a request to create a filter draft.</div>}
        <p className="footnote">TF-IDF similarity, required mention coverage, and preferred mention coverage remain separate. An explicit mention is not proof of proficiency; missing evidence is not evidence of inability.</p>
      </section>
    </div>
    {results && <section className="panel candidates-panel assistant-results">
      <div className="panel-heading"><div><h2>Filtered candidates</h2><p>{results.total} resumes match the applied documented-evidence criteria · analysis {formatDate(rows[0]?.analysis?.created_at || "")}</p></div><button className="secondary" disabled={!selected.length} onClick={exportSelected}>Export selected ({selected.length})</button></div>
      <form className="table-toolbar" onSubmit={search}><label className="searchbox"><span>⌕</span><input aria-label="Search filtered candidates" placeholder="Search name, candidate reference, resume text" value={query} onChange={(event) => setQuery(event.target.value)}/></label><button className="secondary" type="submit">Search results</button><span className="filter-chips">{filters?.required_skills.map((skill) => <Badge key={`r-${skill}`} tone="blue">Required: {skill}</Badge>)}{filters?.preferred_skills.map((skill) => <Badge key={`p-${skill}`}>Preferred: {skill}</Badge>)}{filters?.excluded_skills.map((skill) => <Badge key={`x-${skill}`} tone="amber">Exclude: {skill}</Badge>)}</span></form>
      {compareIds.length > 1 && <div className="comparison-box"><b>Side-by-side evidence · no automatic winner</b><div className="table-wrap"><table><thead><tr><th>Candidate</th><th>Required mention coverage</th><th>Preferred mention coverage</th><th>TF-IDF similarity</th><th>Documented skill evidence</th><th>Review category</th></tr></thead><tbody>{compareIds.map((id) => { const candidate = rows.find((row) => row.candidate_id === id); return candidate ? <tr key={id}><td>{candidate.display_name || candidate.candidate_ref}</td><td>{percent(candidate.analysis?.required_skill_coverage)}</td><td>{percent(candidate.analysis?.preferred_skill_coverage)}</td><td>{percent(candidate.analysis?.lexical_similarity)}</td><td>{candidate.skills_detected.join(", ") || "No skill mentions detected in this run"}</td><td>{humanize(candidate.review_group)}</td></tr> : null; })}</tbody></table></div><button className="text-button" onClick={() => setCompareIds([])}>Close comparison</button></div>}
      <div className="table-toolbar"><span>{selected.length} selected · compare up to five candidates</span><button className="text-button" disabled={!selected.length} onClick={() => { if (selected.length > 100) return; setCompareIds(rows.filter((row) => selected.includes(row.application_id)).slice(0, 5).map((row) => row.candidate_id)); }}>Compare selected</button></div>
      <div className="table-wrap"><table><thead><tr><th>Select</th><th>Candidate</th><th>Required mentions</th><th>Preferred mentions</th><th>TF-IDF similarity</th><th>Evidence details</th><th>Review status</th><th>Analysis</th></tr></thead><tbody>{rows.map((candidate) => <tr key={candidate.application_id}>
        <td><input type="checkbox" aria-label={`Select ${candidate.candidate_ref}`} checked={selected.includes(candidate.application_id)} onChange={() => setSelected((current) => current.includes(candidate.application_id) ? current.filter((id) => id !== candidate.application_id) : current.length < 100 ? [...current, candidate.application_id] : current)}/></td>
        <td><Link className="candidate-link" href={`/jobs/${jobId}/candidates/${candidate.candidate_id}`}><b>{candidate.display_name || candidate.candidate_ref}</b><small>{candidate.candidate_ref}{candidate.duplicate_of_resume_id ? " · possible duplicate" : ""}</small></Link></td>
        <td>{percent(candidate.analysis?.required_skill_coverage)}</td><td>{percent(candidate.analysis?.preferred_skill_coverage)}</td><td>{percent(candidate.analysis?.lexical_similarity)}</td>
        <td><details><summary>{candidate.skills_detected.length} skill mentions · inspect evidence</summary>{candidate.analysis?.matched_requirements?.map((requirement, index) => <RequirementEvidence key={`m-${index}`} item={requirement}/>)}{candidate.analysis?.unresolved_requirements?.map((requirement, index) => <RequirementEvidence key={`u-${index}`} item={requirement}/>)}<Link href={`/jobs/${jobId}/candidates/${candidate.candidate_id}`}>Open full evidence and source pages →</Link></details></td>
        <td><select className="status-select" aria-label={`Manual status for ${candidate.candidate_ref}`} value={candidate.review_status} onChange={(event) => updateStatus(candidate, event.target.value)}>{["needs_review","shortlisted","interview","hired","withdrawn"].map((status) => <option key={status} value={status}>{humanize(status)}</option>)}</select></td>
        <td><Badge tone="green">{candidate.analysis ? "Analyzed" : "Pending"}</Badge></td>
      </tr>)}</tbody></table>{!rows.length && <div className="empty-inline">No candidates match these documented-evidence filters.</div>}</div>
      <div className="pagination"><span>Showing {results.total ? offset + 1 : 0}–{Math.min(offset + rows.length, results.total)} of {results.total}</span><div><button className="secondary" disabled={!offset || loading} onClick={() => void changePage(Math.max(0, offset - 25))}>Previous</button><button className="secondary" disabled={offset + 25 >= results.total || loading} onClick={() => void changePage(offset + 25)}>Next</button></div></div>
      <p className="footnote">Review categories organize human review only. Candidate decisions and shortlisting remain manual; ResumeAI does not produce a hiring recommendation.</p>
    </section>}
  </>;
}

function FilterGroup({ title, values }: { title: string; values: string[] }) {
  return <div><b>{title}</b>{values.length ? <ul>{values.map((value) => <li key={value}>{value}</li>)}</ul> : <p>None</p>}</div>;
}

function RequirementEvidence({ item }: { item: Record<string, unknown> }) {
  const text = String(item.text || "Requirement");
  const status = String(item.status || "not found");
  const evidence = Array.isArray(item.evidence) ? item.evidence as Array<Record<string, unknown>> : [];
  return <div className="evidence-item"><div className="evidence-heading"><b>{text}</b><Badge tone={status === "matched" ? "green" : "amber"}>{humanize(status)}</Badge></div>{evidence.map((source, index) => <blockquote key={index}><p>{String(source.excerpt || "Evidence recorded")}</p><small>Page {String(source.page_number ?? "unknown")} · {String(source.section || "section unclear")}</small></blockquote>)}{!evidence.length && <small>Not found in extracted evidence. This does not indicate lack of ability.</small>}</div>;
}

function sortToApi(field: string) {
  const fields: Record<string, string> = { required_skill_coverage: "required_coverage", preferred_skill_coverage: "preferred_coverage", tfidf_similarity: "lexical_similarity", internship_evidence: "internship_evidence", analysis_date: "analysis_date", processing_status: "processing_status" };
  return fields[field] || "required_coverage";
}

function percent(value?: number | null) { return value == null ? <span className="muted">Unknown</span> : <b>{Math.round(value * 100)}%</b>; }
function downloadBlob(blob: Blob, filename: string) { const url = URL.createObjectURL(blob); const link = document.createElement("a"); link.href = url; link.download = filename; link.click(); URL.revokeObjectURL(url); }

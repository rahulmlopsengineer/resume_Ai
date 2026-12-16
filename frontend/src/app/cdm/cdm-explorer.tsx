"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, PageHeader, useAuth } from "../components";
import { apiRequest } from "@/lib/api";

type Job = { id: string; title: string; candidate_count: number };
type Candidate = { candidate_id: string; candidate_ref: string; processing_status: string; display_name: string | null };
type CdmPayload = Record<string, unknown>;

export default function CDMExplorer() {
  const { base, token } = useAuth();
  const [schema, setSchema] = useState<CdmPayload | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [jobId, setJobId] = useState("");
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [selected, setSelected] = useState<CdmPayload | null>(null);
  const [jobPayload, setJobPayload] = useState<CdmPayload | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!token) return;
    let live = true;
    void Promise.all([
      apiRequest<CdmPayload>(base, token, "/cdm/schema"),
      apiRequest<{ items: Job[] }>(base, token, "/jobs?limit=100"),
    ]).then(([schemaResult, jobResult]) => {
      if (!live) return;
      setSchema(schemaResult); setJobs(jobResult.items);
    }).catch((cause: unknown) => { if (live) setError(messageOf(cause)); });
    return () => { live = false; };
  }, [base, token]);

  const loadJob = useCallback(async (id: string) => {
    setJobId(id); setSelected(null); setJobPayload(null); setCandidates([]); setError("");
    if (!id) return;
    setBusy(true);
    try {
      const [job, candidateResult] = await Promise.all([
        apiRequest<CdmPayload>(base, token, `/jobs/${id}/cdm`),
        apiRequest<{ items: Candidate[] }>(base, token, `/jobs/${id}/candidates?limit=100`),
      ]);
      setJobPayload(job); setCandidates(candidateResult.items);
    } catch (cause) { setError(messageOf(cause)); }
    finally { setBusy(false); }
  }, [base, token]);

  async function loadCandidate(id: string) {
    if (!jobId) return;
    setBusy(true); setSelected(null); setError("");
    try { setSelected(await apiRequest<CdmPayload>(base, token, `/jobs/${jobId}/candidates/${id}/cdm`)); }
    catch (cause) { setError(messageOf(cause)); }
    finally { setBusy(false); }
  }

  return <>
    <PageHeader eyebrow="COMMON DATA MODEL" title="CDM Explorer" description="Inspect the versioned job and evidence-linked resume records exposed by the API." />
    {error && <div className="alert error" role="alert">{error}</div>}
    <section className="panel">
      <div className="panel-heading"><div><h2>Choose a job</h2><p>Data is loaded from your authenticated recruiter workspace.</p></div><Badge tone="blue">{String(schema?.schema_version || "Loading schema")}</Badge></div>
      <label className="model-filters">Job<select value={jobId} onChange={(event) => void loadJob(event.target.value)}><option value="">Select a job</option>{jobs.map((job) => <option key={job.id} value={job.id}>{job.title} · {job.candidate_count} candidates</option>)}</select></label>
      {busy && <p className="muted" role="status">Loading CDM data…</p>}
    </section>
    {jobId && <section className="panel" style={{ marginTop: 16 }}>
      <div className="panel-heading"><div><h2>Job CDM</h2><p>Job requirements keep their original text and importance.</p></div></div>
      {jobPayload && <pre style={jsonStyle}>{JSON.stringify(jobPayload, null, 2)}</pre>}
    </section>}
    {jobId && <section className="panel" style={{ marginTop: 16 }}>
      <div className="panel-heading"><div><h2>Candidate resume CDM</h2><p>Only successfully processed resumes can be represented. Evidence contains source passages and page references.</p></div></div>
      {candidates.length === 0 ? <p className="muted">No candidates found for this job.</p> : <div className="model-filters"><label>Candidate<select defaultValue="" onChange={(event) => { if (event.target.value) void loadCandidate(event.target.value); }}><option value="">Select a candidate</option>{candidates.map((candidate) => <option key={candidate.candidate_id} value={candidate.candidate_id}>{candidate.candidate_ref}{candidate.display_name ? ` · ${candidate.display_name}` : ""} · {candidate.processing_status}</option>)}</select></label></div>}
      {selected && <pre style={jsonStyle}>{JSON.stringify(selected, null, 2)}</pre>}
    </section>}
    {schema && <details className="panel" style={{ marginTop: 16 }}><summary><b>Schema contract</b></summary><pre style={jsonStyle}>{JSON.stringify(schema, null, 2)}</pre></details>}
  </>;
}

const jsonStyle = { maxHeight: 560, overflow: "auto", whiteSpace: "pre-wrap" as const, overflowWrap: "anywhere" as const, padding: 16, borderRadius: 10, background: "#f6f8fb", fontSize: 12 };
function messageOf(value: unknown) { return value instanceof Error ? value.message : "Could not load CDM data."; }

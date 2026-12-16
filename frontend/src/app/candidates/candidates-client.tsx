/* eslint-disable react-hooks/set-state-in-effect */
"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { Badge, PageHeader, useAuth } from "../components";
import { errorMessage, humanize } from "@/lib/utils";

type Job = { id: string; title: string };
type Candidate = {
  application_id: string;
  candidate_id: string;
  candidate_ref: string;
  display_name?: string | null;
  review_status: string;
  task_status?: string;
  analysis?: {
    analysis_status?: string;
    matched_requirements?: Array<{ kind: string; status: string }>;
    unresolved_requirements?: Array<{ kind: string; status: string }>;
  } | null;
};

function requiredEvidenceSummary(analysis: Candidate["analysis"]): string {
  if (!analysis) return "Run analysis to inspect requirement evidence.";
  const matched = (analysis.matched_requirements ?? []).filter(
    (item) => item.kind === "required" && item.status === "matched",
  ).length;
  const toReview = (analysis.unresolved_requirements ?? []).filter(
    (item) => item.kind === "required",
  ).length;
  if (matched + toReview === 0) return "No evaluable required requirements.";
  return `${matched} required ${matched === 1 ? "requirement" : "requirements"} with matching text · ${toReview} to review`;
}

export default function Candidates() {
  const { base, token } = useAuth();
  const [jobs, setJobs] = useState<Job[]>([]);
  const [jobId, setJobId] = useState("");
  const [rows, setRows] = useState<Candidate[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [searchDraft, setSearchDraft] = useState("");
  const [search, setSearch] = useState("");
  const [reviewStatus, setReviewStatus] = useState("");
  const [loadingJobs, setLoadingJobs] = useState(true);
  const [loadingCandidates, setLoadingCandidates] = useState(false);
  const [error, setError] = useState("");
  const selectedJob = useMemo(() => jobs.find((job) => job.id === jobId), [jobs, jobId]);

  useEffect(() => {
    const initialSearch = new URLSearchParams(window.location.search).get("search")?.trim() ?? "";
    if (initialSearch) { setSearchDraft(initialSearch); setSearch(initialSearch); }
  }, []);

  useEffect(() => {
    let live = true;
    const load = async () => {
      setLoadingJobs(true);
      try {
        const response = await fetch(`${base}/jobs?limit=100`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!response.ok) throw new Error(await errorMessage(response));
        const result = await response.json();
        if (!live) return;
        const items: Job[] = result.items ?? [];
        setJobs(items);
        setJobId((current) => current || items[0]?.id || "");
        setError("");
      } catch (cause) {
        if (live) setError(cause instanceof Error ? cause.message : String(cause));
      } finally {
        if (live) setLoadingJobs(false);
      }
    };
    void load();
    return () => { live = false; };
  }, [base, token]);

  useEffect(() => {
    if (!jobId) return;
    let live = true;
    const load = async () => {
      setLoadingCandidates(true);
      setError("");
      try {
        const query = new URLSearchParams({ limit: "25", offset: String(offset) });
        if (search) query.set("q", search);
        if (reviewStatus) query.set("review_status", reviewStatus);
        const response = await fetch(`${base}/jobs/${jobId}/candidates?${query}`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!response.ok) throw new Error(await errorMessage(response));
        const result = await response.json();
        if (live) { setRows(result.items ?? []); setTotal(result.total ?? 0); }
      } catch (cause) {
        if (live) setError(cause instanceof Error ? cause.message : String(cause));
      } finally {
        if (live) setLoadingCandidates(false);
      }
    };
    void load();
    return () => { live = false; };
  }, [base, token, jobId, offset, search, reviewStatus]);

  return (
    <>
      <PageHeader
        eyebrow="TALENT PIPELINE"
        title="Candidates"
        description="Review candidates job by job, with links back to the resume evidence."
      />
      <section className="panel">
        <div className="candidate-toolbar">
          <label>
            Job
            <select value={jobId} onChange={(event) => { setJobId(event.target.value); setOffset(0); }} disabled={!jobs.length}>
              {jobs.map((job) => <option key={job.id} value={job.id}>{job.title}</option>)}
            </select>
          </label>
          <form className="candidate-search" onSubmit={(event) => { event.preventDefault(); setOffset(0); setSearch(searchDraft.trim()); }}>
            <label htmlFor="candidate-search">Search this job’s candidates</label>
            <div><input id="candidate-search" value={searchDraft} onChange={(event) => setSearchDraft(event.target.value)} placeholder="Name, resume text, or skill" /><button className="secondary" type="submit">Search</button></div>
          </form>
          <label>
            Review status
            <select value={reviewStatus} onChange={(event) => { setReviewStatus(event.target.value); setOffset(0); }}>
              <option value="">All statuses</option>
              {["needs_review", "shortlisted", "interview", "hired", "withdrawn"].map((status) => <option key={status} value={status}>{humanize(status)}</option>)}
            </select>
          </label>
        </div>
        {selectedJob && <p className="muted small">Showing applicants for <b>{selectedJob.title}</b>. Open a candidate to inspect source passages and review notes.</p>}
        <p className="candidate-context-link"><Link href={`/jobs/${jobId}#candidate-review`}>Open full review workspace for sorting, comparison, and bulk actions →</Link></p>
        <div className="table-wrap candidate-desktop-table">
          <table>
            <thead><tr><th>Candidate</th><th>Required evidence</th><th>Review</th><th>Analysis</th><th></th></tr></thead>
            <tbody>
              {rows.map((candidate) => (
                <tr key={candidate.application_id}>
                  <td><Link className="candidate-link" href={`/jobs/${jobId}/candidates/${candidate.candidate_id}`}><b>{candidate.display_name || candidate.candidate_ref}</b><small>{candidate.candidate_ref}</small></Link></td>
                  <td>{requiredEvidenceSummary(candidate.analysis)}</td>
                  <td><Badge tone={candidate.review_status === "shortlisted" ? "green" : "gray"}>{humanize(candidate.review_status)}</Badge></td>
                  <td><Badge tone={candidate.analysis?.analysis_status === "complete" ? "green" : "amber"}>{humanize(candidate.analysis?.analysis_status || candidate.task_status || "not analyzed")}</Badge></td>
                  <td><Link className="arrow" href={`/jobs/${jobId}/candidates/${candidate.candidate_id}`}>Review →</Link></td>
                </tr>
              ))}
            </tbody>
          </table>
          {error && <div role="alert" className="alert error">{error}</div>}
          {loadingJobs || loadingCandidates ? <div className="empty-inline table-empty">Loading candidates…</div> : null}
          {!loadingJobs && !loadingCandidates && !error && !rows.length && <div className="empty-inline table-empty">{jobs.length ? "No candidates match this view." : "Create a job before adding candidates."}</div>}
        </div>
        <div className="candidate-cards">{rows.map((candidate) => <article className="candidate-mobile-card" key={candidate.application_id}><div><Link href={`/jobs/${jobId}/candidates/${candidate.candidate_id}`}><b>{candidate.display_name || candidate.candidate_ref}</b></Link><small>{candidate.candidate_ref}</small></div><p>{requiredEvidenceSummary(candidate.analysis)}</p><div><Badge tone={candidate.review_status === "shortlisted" ? "green" : "gray"}>{humanize(candidate.review_status)}</Badge><Badge tone={candidate.analysis?.analysis_status === "complete" ? "green" : "amber"}>{humanize(candidate.analysis?.analysis_status || candidate.task_status || "not analyzed")}</Badge></div><Link href={`/jobs/${jobId}/candidates/${candidate.candidate_id}`}>Review evidence →</Link></article>)}</div>
        <div className="pagination"><span>Showing {total ? offset + 1 : 0}–{Math.min(offset + 25, total)} of {total}</span><div><button className="secondary" disabled={!offset || loadingCandidates} onClick={() => setOffset(Math.max(0, offset - 25))}>Previous</button><button className="secondary" disabled={offset + 25 >= total || loadingCandidates} onClick={() => setOffset(offset + 25)}>Next</button></div></div>
        <p className="footnote">Detected mentions help locate resume text. They do not prove proficiency, and missing text is not evidence that a person lacks a skill. Recruiters make all review decisions.</p>
      </section>
    </>
  );
}

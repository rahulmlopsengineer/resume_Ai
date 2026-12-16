"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useAuth, PageHeader, Badge } from "./components";
import { formatDate, humanize } from "@/lib/utils";
import { apiRequest, isDashboardSummary, isApiPage, isJobListItem, type DashboardSummary, type JobListItem } from "@/lib/api";

type Batch = { batch_id: string; job_id: string; job_title: string; total_files: number; counts: Record<string, number>; created_at: string };
const tiles: Array<{key: keyof DashboardSummary; name: string; icon: string; tone: string}> = [
  { key: "jobs", name: "Jobs", icon: "▤", tone: "blue" },
  { key: "candidates", name: "Resumes uploaded", icon: "◉", tone: "violet" },
  { key: "awaiting_processing", name: "Processing", icon: "◷", tone: "amber" },
  { key: "awaiting_review", name: "Awaiting review", icon: "◎", tone: "green" },
];

export default function Home() {
  const { base, token } = useAuth();
  const [data, setData] = useState<DashboardSummary | null>(null);
  const [jobs, setJobs] = useState<JobListItem[]>([]);
  const [batches, setBatches] = useState<Batch[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const [summary, jobPage] = await Promise.all([
          apiRequest<DashboardSummary>(base, token, "/dashboard/summary", { signal: controller.signal }, isDashboardSummary),
          apiRequest<{items: JobListItem[]; total: number}>(base, token, "/jobs?limit=5", { signal: controller.signal }, value => isApiPage(value, isJobListItem)),
        ]);
        if (controller.signal.aborted) return;
        setData(summary);
        setJobs(jobPage.items);
        const batchPages = await Promise.all(jobPage.items.map(async job => {
          const page = await apiRequest<{items: Batch[]}>(base, token, `/jobs/${job.id}/resume-batches?limit=5`, { signal: controller.signal });
          return page.items.map(batch => ({ ...batch, job_title: job.title }));
        }));
        if (!controller.signal.aborted) setBatches(batchPages.flat().sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 5));
      } catch (e) {
        if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "Could not load your workspace.");
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    void load();
    return () => controller.abort();
  }, [base, token]);

  const activity = data?.recent_activity || [];
  const hasAnalysis = jobs.some(job => Boolean(job.latest_run_id));
  const workflow = [
    { label: "Job created", state: data?.jobs ? "complete" : "pending" },
    { label: "Resumes uploaded", state: data?.candidates ? "complete" : "pending" },
    { label: "Processing", state: data?.awaiting_processing ? "current" : data?.processed_resumes ? "complete" : "pending" },
    { label: "Matching", state: hasAnalysis ? "complete" : data?.processed_resumes ? "current" : "pending" },
    { label: "Review", state: data?.awaiting_review ? "current" : data?.shortlisted ? "complete" : "pending" },
  ];
  return <>
    <PageHeader eyebrow="RECRUITING OVERVIEW" title="Your workspace" description="A clear view of the roles, resumes, and reviews in progress." action={<div className="header-action"><Link className="secondary" href={jobs[0] ? `/jobs/${jobs[0].id}#resumes` : "/jobs"}>↑ Upload resumes</Link><Link className="primary" href="/jobs?new=1">＋ Create job</Link></div>} />
    {error && <div className="alert error" role="alert">Couldn’t load the latest workspace data: {error}</div>}
    <section className="workflow-panel panel" aria-label="Recruitment workflow"><div><span className="eyebrow">YOUR WORKFLOW</span><h2>From a role to a considered review</h2></div><ol className="workflow-steps">{workflow.map((step,index)=><li className={step.state} key={step.label}><span className="workflow-dot">{step.state==="complete"?"✓":index+1}</span><span>{step.label}</span></li>)}</ol></section>
    <section className="metrics-grid" aria-label="Workspace metrics">{tiles.map(tile => <div className="metric-card" key={tile.key}><div className={`metric-icon ${tile.tone}`} aria-hidden="true">{tile.icon}</div><div className="metric-label">{tile.name}</div><div className="metric-value">{loading ? "—" : String(data?.[tile.key] ?? 0)}</div></div>)}</section>
    <section className="dashboard-grid dashboard-lower">
      <div className="panel"><div className="panel-heading"><div><h2>Recent jobs</h2><p>Roles in your recruiting workspace</p></div><Link className="text-button" href="/jobs">View all jobs →</Link></div>
        {jobs.length ? <div className="recent-list">{jobs.map(job => <Link className="recent-row" href={`/jobs/${job.id}`} key={job.id}><span className="recent-icon blue">▤</span><span className="recent-main"><b>{job.title}</b><small>{job.requirements_count} requirements · {job.candidate_count} resumes</small></span><span className="recent-date">{formatDate(job.created_at)}</span><span className="arrow" aria-hidden="true">→</span></Link>)}</div> : <Empty title={loading ? "Loading your jobs" : "No jobs yet"} text="Create a role to start organizing requirements and resumes." link="/jobs" linkText="Open job postings" />}
      </div>
      <div className="panel"><div className="panel-heading"><div><h2>Latest resume batches</h2><p>Processing progress from your recent uploads</p></div><Link className="text-button" href="/batches">View all →</Link></div>
        {batches.length ? <div className="recent-list">{batches.map(batch => { const completed=batch.counts.completed||0, failed=batch.counts.failed||0, active=(batch.counts.queued||0)+(batch.counts.processing||0)+(batch.counts.retrying||0); return <Link className="recent-row batch-row" href={`/batches/${batch.batch_id}`} key={batch.batch_id}><span className="recent-icon violet">⇧</span><span className="recent-main"><b>{batch.job_title} · Batch {batch.batch_id.slice(0,8).toUpperCase()}</b><small>{batch.total_files} files · {completed} completed · {active} processing · {failed} failed</small></span><Badge tone={failed ? "amber" : active ? "blue" : "green"}>{failed ? "Review failures" : active ? "Processing" : "Complete"}</Badge></Link>; })}</div> : <Empty title={loading ? "Loading batches" : "No resume batches yet"} text="Uploaded resume files and processing states will appear here." link="/jobs" linkText="Go to jobs" />}
      </div>
      <div className="panel activity-panel"><div className="panel-heading"><div><h2>Recruitment activity</h2><p>Recent actions recorded by the API</p></div><span className="subtle-icon" aria-hidden="true">◷</span></div>{activity.length ? <div className="activity-list">{activity.map((item, i) => <div className="activity-row" key={String(item.event_id || i)}><span className="activity-mark" aria-hidden="true">{activityIcon(String(item.action))}</span><div><b>{humanize(String(item.action))}</b><small>{formatDate(String(item.created_at || ""))}</small></div><Badge tone="gray">Recorded</Badge></div>)}</div> : <div className="empty-inline"><span aria-hidden="true">◌</span><b>{loading ? "Loading activity" : "No recent activity"}</b><p>Recorded job, analysis, and review actions will show here.</p></div>}</div>
      <div className="panel quick-panel"><div className="panel-heading"><div><h2>Continue your workflow</h2><p>Move through each review step</p></div></div><Link className="quick-link" href="/jobs"><span className="quick-icon blue" aria-hidden="true">▤</span><span><b>Manage job requirements</b><small>Create or update a role</small></span><span className="arrow" aria-hidden="true">→</span></Link><Link className="quick-link" href="/batches"><span className="quick-icon violet" aria-hidden="true">⇧</span><span><b>Check resume processing</b><small>Review completed and failed files</small></span><span className="arrow" aria-hidden="true">→</span></Link><Link className="quick-link" href="/candidates"><span className="quick-icon green" aria-hidden="true">◉</span><span><b>Review candidates</b><small>Inspect evidence and decide manually</small></span><span className="arrow" aria-hidden="true">→</span></Link></div>
    </section>
    <div className="footnote">ResumeAI surfaces detected resume mentions and document similarity. These signals do not establish proficiency or predict hiring success. Review the supporting evidence before making a decision.</div>
  </>;
}

function Empty({ title, text, link, linkText }: {title: string; text: string; link: string; linkText: string}) { return <div className="empty-inline"><b>{title}</b><p>{text}</p><Link className="text-button" href={link}>{linkText} →</Link></div>; }
function activityIcon(s: string) { return s.includes("note") ? "✎" : s.includes("review") ? "◎" : s.includes("job") ? "▤" : "↻"; }

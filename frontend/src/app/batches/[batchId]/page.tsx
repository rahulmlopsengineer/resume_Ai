/* eslint-disable @typescript-eslint/no-explicit-any, react-hooks/set-state-in-effect */
"use client";

import { useAuth, PageHeader, Badge } from "../../components";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { errorMessage, formatDate, humanize } from "@/lib/utils";
import Link from "next/link";

type BatchTask = {
  task_id: string;
  resume_id: string;
  status: string;
  attempt_count: number;
  error_code: string | null;
  error_message: string | null;
  updated_at: string;
};

export default function BatchDetail() {
  const { batchId } = useParams<{ batchId: string }>();
  const { base, token } = useAuth();
  const [batch, setBatch] = useState<any>(null);
  const [tasks, setTasks] = useState<BatchTask[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [retryCategory, setRetryCategory] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const headers = useMemo(() => ({ Authorization: `Bearer ${token}` }), [token]);
  const failedCategories = useMemo(
    () => [...new Set(tasks.filter((task) => task.status === "failed").map((task) => task.error_code).filter((code): code is string => Boolean(code)))],
    [tasks],
  );

  const load = useCallback(async () => {
    const [batchResponse, tasksResponse] = await Promise.all([
      fetch(`${base}/batches/${batchId}`, { headers }),
      fetch(`${base}/batches/${batchId}/tasks`, { headers }),
    ]);
    if (!batchResponse.ok) throw new Error(await errorMessage(batchResponse));
    if (!tasksResponse.ok) throw new Error(await errorMessage(tasksResponse));
    setBatch(await batchResponse.json());
    setTasks((await tasksResponse.json()).tasks);
    setSelected([]);
  }, [base, batchId, headers]);

  useEffect(() => {
    load().catch((cause) => setError(String(cause)));
  }, [load]);

  async function recover(body: { task_ids?: string[]; error_code?: string; limit?: number }, description: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await fetch(`${base}/batches/${batchId}/retry-failed`, {
        method: "POST",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!response.ok) throw new Error(await errorMessage(response));
      const result = await response.json();
      setNotice(result.queued_count ? `${result.queued_count} failed task(s) queued for ${description}.` : "No failed tasks matched that recovery request.");
      await load();
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  }

  async function retrySelected() {
    if (!selected.length) return;
    if (!window.confirm(`Retry ${selected.length} selected failed task(s)? Original files must still be available.`)) return;
    await recover({ task_ids: selected }, "selected-task recovery");
  }

  async function retryByCategory() {
    if (!retryCategory) return;
    if (!window.confirm(`Retry every failed ${retryCategory} task in this batch? Original files must still be available.`)) return;
    await recover({ error_code: retryCategory, limit: 100 }, retryCategory);
  }

  async function retryOne(taskId: string) {
    if (!window.confirm("Retry this failed task? Its original file must still be available.")) return;
    await recover({ task_ids: [taskId] }, "selected-task recovery");
  }

  async function deleteSelectedData() {
    if (!selected.length) return;
    const confirmed = window.confirm(
      `Permanently erase stored files, extracted text, structured resume data, and analyses for ${selected.length} selected failed resume(s)? Application and recruiter review history will remain. This cannot be undone.`,
    );
    if (!confirmed) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await fetch(`${base}/batches/${batchId}/delete-failed-data`, {
        method: "POST",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify({ task_ids: selected }),
      });
      if (!response.ok) throw new Error(await errorMessage(response));
      const result = await response.json();
      setNotice(`${result.deleted_count} selected resume record(s) had their content and derived data erased. Application and recruiter review history was retained.`);
      await load();
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(false);
    }
  }

  function toggleTask(taskId: string) {
    setSelected((current) => current.includes(taskId)
      ? current.filter((id) => id !== taskId)
      : [...current, taskId]);
  }

  return <>
    <div className="breadcrumbs"><Link href="/batches">Batches</Link><span>›</span>Batch details</div>
    <PageHeader
      eyebrow="PROCESSING BATCH"
      title={batch ? `Batch ${batch.batch_id.slice(0, 8).toUpperCase()}` : "Batch details"}
      description="Per-file processing status and recovery actions. Retry requests are explicit and verify that each original file is still stored."
      action={<button className="secondary" disabled={busy} onClick={() => load().catch((cause) => setError(String(cause)))}>↻ Refresh status</button>}
    />
    {error && <div className="alert error">{error}</div>}
    {notice && <div className="alert success">{notice}</div>}
    {batch && <>
      <div className="metrics-grid compact">
        {Object.entries(batch.counts).map(([key, value]) => <div className="metric-card" key={key}>
          <div className="metric-label">{humanize(key)}</div><div className="metric-value">{String(value)}</div>
        </div>)}
      </div>
      <section className="panel">
        <div className="panel-heading"><div><h2>Failed-task recovery and cleanup</h2><p>Retry selected failed tasks or erase selected failed resume content. Deletion removes the file, extracted text, structured data, and analyses; application and review history remains.</p></div></div>
        <div className="header-action">
          <button className="secondary" disabled={busy || !selected.length} onClick={retrySelected}>Retry selected ({selected.length})</button>
          <button className="danger-button" disabled={busy || !selected.length} onClick={deleteSelectedData}>Delete selected resume data ({selected.length})</button>
          <label className="small">Failure category <select aria-label="Failure category" value={retryCategory} onChange={(event) => setRetryCategory(event.target.value)} disabled={busy || !failedCategories.length}>
            <option value="">Choose a category</option>{failedCategories.map((category) => <option value={category} key={category}>{humanize(category)}</option>)}
          </select></label>
          <button className="secondary" disabled={busy || !retryCategory} onClick={retryByCategory}>Retry category</button>
        </div>
        <div className="table-wrap"><table><thead><tr><th>Select</th><th>Task</th><th>Resume ID</th><th>Status</th><th>Attempts</th><th>Error</th><th>Updated</th><th>Action</th></tr></thead>
          <tbody>{tasks.map((task) => <tr key={task.task_id}>
            <td>{task.status === "failed" && <input type="checkbox" aria-label={`Select failed task ${task.task_id.slice(0, 8)}`} checked={selected.includes(task.task_id)} disabled={busy} onChange={() => toggleTask(task.task_id)} />}</td>
            <td>{task.task_id.slice(0, 8).toUpperCase()}</td><td>{task.resume_id.slice(0, 8)}</td>
            <td><Badge tone={task.status === "completed" ? "green" : task.status === "failed" ? "red" : "amber"}>{humanize(task.status)}</Badge></td>
            <td>{task.attempt_count}</td><td>{task.error_message || task.error_code || "—"}</td><td>{formatDate(task.updated_at)}</td>
            <td>{task.status === "failed" ? <button className="text-button" disabled={busy} onClick={() => retryOne(task.task_id)}>Retry</button> : "—"}</td>
          </tr>)}</tbody>
        </table>{!tasks.length && <div className="empty-inline table-empty">No tasks are recorded for this batch.</div>}</div>
      </section>
    </>}
  </>;
}

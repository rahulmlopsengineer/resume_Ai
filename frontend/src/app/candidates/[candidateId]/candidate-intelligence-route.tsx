"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useAuth } from "../../components";
import { apiRequest } from "@/lib/api";

export default function CandidateIntelligenceRoute() {
  const { candidateId } = useParams<{ candidateId: string }>(); const router = useRouter(); const { base, token } = useAuth(); const [error, setError] = useState("");
  useEffect(() => { if (!token) return; let active = true; apiRequest<{ job_id: string }>(base, token, `/candidates/${candidateId}/profile`).then(result => { if (active) router.replace(`/jobs/${result.job_id}/candidates/${candidateId}`); }).catch(cause => { if (active) setError(cause instanceof Error ? cause.message : "Could not open candidate profile."); }); return () => { active = false; }; }, [base, token, candidateId, router]);
  return <section className="panel empty-state"><h1>Candidate intelligence</h1>{error ? <div className="alert error" role="alert">{error}</div> : <p>Opening the latest job-scoped candidate profile…</p>}</section>;
}

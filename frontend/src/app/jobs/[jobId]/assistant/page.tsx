import RecruiterAssistant from "./assistant-client";

export default async function CandidateDiscoveryPage({
  params,
}: {
  params: Promise<{ jobId: string }>;
}) {
  const { jobId } = await params;
  return <RecruiterAssistant jobId={jobId} />;
}

import CandidatesClient from "./candidates-client";

// AppShell intentionally shows the recruiter sign-in gate before rendering
// client route content, so this segment cannot participate in instant checks.
export const instant = false;

export default function CandidatesPage() {
  return <CandidatesClient />;
}

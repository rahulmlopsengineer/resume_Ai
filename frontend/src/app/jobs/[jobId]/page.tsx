import JobClient from "./job-client";

// The recruiter workspace is hidden until its client-side API token is provided.
export const instant = false;

export default function JobPage() {
  return <JobClient />;
}

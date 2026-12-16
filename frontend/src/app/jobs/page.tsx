import JobsClient from "./jobs-client";

// The authenticated workspace is intentionally gated by the client-side token screen.
export const instant = false;

export default function JobsPage() {
  return <JobsClient />;
}

import ShortlistClient from "./shortlist-client";

// AppShell intentionally gates client route content behind recruiter sign-in.
export const instant = false;

export default function ShortlistPage() {
  return <ShortlistClient />;
}

import HomeClient from "./home-client";

// The shared AppShell intentionally renders the token gate instead of route
// content until authentication succeeds. Instant-navigation validation cannot
// inspect this segment while it is gated, so opt out for this route only.
export const instant = false;

export default function HomePage() {
  return <HomeClient />;
}

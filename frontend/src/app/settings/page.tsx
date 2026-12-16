import SettingsClient from "./settings-client";

// Settings uses the recruiter browser session and is gated by the client AppShell.
export const instant = false;

export default function SettingsPage() {
  return <SettingsClient />;
}

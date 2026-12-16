import ModelManagementClient from "./model-management-client";

// AppShell intentionally shows the recruiter sign-in gate before rendering
// client route content, so this segment cannot participate in instant checks.
export const instant = false;

export default function ModelManagementPage() {
  return <ModelManagementClient />;
}

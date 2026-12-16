import BatchesClient from "./batches-client";

// Authenticated batch data loads on the client, so opt out of instant navigation.
export const instant = false;

export default function BatchesPage() {
  return <BatchesClient />;
}

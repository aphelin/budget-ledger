import { StatusCard } from "@/components/status-card";

// Streams first while the server checks the session with the API; a quick API never shows it.
export default function Loading() {
  return (
    <StatusCard title="Budget Ledger" role="status" label="Loading Budget Ledger">
      <span className="skeleton auth-gate-loader-bar" aria-hidden="true" />
    </StatusCard>
  );
}

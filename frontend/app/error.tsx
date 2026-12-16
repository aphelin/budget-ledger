"use client";

import { StatusCard } from "@/components/status-card";

export default function AppError({ retry }: { error: unknown; retry: () => void }) {
  return (
    <StatusCard title="Something went wrong" role="alert" heading>
      <p className="status-card-copy">Budget Ledger could not show this page.</p>
      <button className="btn btn-dark" type="button" onClick={retry}>
        Try again
      </button>
    </StatusCard>
  );
}

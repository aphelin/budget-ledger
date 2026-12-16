"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";

import { StatusCard } from "./status-card";

export function BackendUnavailable({ message }: { message: string }) {
  const router = useRouter();
  const [retrying, startRetry] = useTransition();
  return (
    <StatusCard title="Can't reach Budget Ledger" role="alert">
      <p className="msg-error">{message}</p>
      <button
        className="btn btn-dark"
        type="button"
        disabled={retrying}
        onClick={() => startRetry(() => router.refresh())}
      >
        Retry
      </button>
    </StatusCard>
  );
}

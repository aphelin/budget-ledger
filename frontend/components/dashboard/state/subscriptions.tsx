"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";

import { api, errorMessage, type SubscriptionListResponse } from "@/lib/ledger";
import { createWorkspaceContext } from "./context";
import { useWorkspaceSync } from "./sync";

export type SubscriptionsState = {
  data: SubscriptionListResponse | null;
  loading: boolean;
  error: string;
  activeCount: number;
};

const [SubscriptionsContext, useSubscriptions] =
  createWorkspaceContext<SubscriptionsState>("Subscriptions");
export { useSubscriptions };

export function SubscriptionsProvider({ children }: { children: ReactNode }) {
  const { ready, refreshKey } = useWorkspaceSync();
  const [data, setData] = useState<SubscriptionListResponse | null>(null);
  // Starts loading: the first fetch only waits for due cycles to be billed.
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!ready) return;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    api<SubscriptionListResponse>("/subscriptions", { signal: controller.signal })
      .then((next) => {
        if (controller.signal.aborted) return;
        setData(next);
        setLoading(false);
      })
      .catch((reason) => {
        if (controller.signal.aborted) return;
        setError(errorMessage(reason));
        setLoading(false);
      });
    return () => controller.abort();
  }, [ready, refreshKey]);

  const value = useMemo(
    () => ({ data, loading, error, activeCount: data?.summary.active_count ?? 0 }),
    [data, loading, error],
  );
  return <SubscriptionsContext value={value}>{children}</SubscriptionsContext>;
}

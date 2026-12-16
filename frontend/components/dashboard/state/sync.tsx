"use client";

import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { materializeDueSubscriptions } from "@/lib/ledger";
import { useToast } from "../../toast";
import { createWorkspaceContext } from "./context";

export type WorkspaceSync = {
  /** False until due subscription cycles are billed; reads that include them wait for it. */
  ready: boolean;
  /** Bumped by refreshAll; every server-backed list refetches when it changes. */
  refreshKey: number;
  refreshAll: () => void;
};

const [SyncContext, useWorkspaceSync] = createWorkspaceContext<WorkspaceSync>("WorkspaceSync");
export { useWorkspaceSync };

export function SyncProvider({ children }: { children: ReactNode }) {
  const { toast } = useToast();
  const [ready, setReady] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void materializeDueSubscriptions(controller.signal).then((failure) => {
      if (controller.signal.aborted) return;
      if (failure) {
        toast({
          tone: "warning",
          title: "Due subscription charges not added",
          description: failure,
        });
      }
      setReady(true);
    });
    return () => controller.abort();
  }, [toast]);

  const refreshAll = useCallback(() => setRefreshKey((key) => key + 1), []);
  const value = useMemo(() => ({ ready, refreshKey, refreshAll }), [ready, refreshKey, refreshAll]);
  return <SyncContext value={value}>{children}</SyncContext>;
}

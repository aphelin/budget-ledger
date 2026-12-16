"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useMemo, type ReactNode } from "react";

import type { PeriodSelection } from "@/lib/ledger";
import type { WorkspaceView } from "../types";
import {
  PERIOD_KEYS,
  patchedHref,
  readFilters,
  readPeriod,
  viewFromPathname,
  workspaceHref,
  type WorkspaceFilters,
  type WorkspaceQueryPatch,
} from "../workspace-url";
import { createWorkspaceContext } from "./context";

export type WorkspaceRoute = {
  view: WorkspaceView;
  /** The period in the URL; null means the ledger's current month. */
  periodParam: PeriodSelection | null;
  filters: WorkspaceFilters;
  hrefFor: (view: WorkspaceView, patch?: WorkspaceQueryPatch) => string;
  /** Opens a view as a new history entry. */
  navigate: (view: WorkspaceView, patch?: WorkspaceQueryPatch) => void;
  /** Updates the query string in place, without a server round trip. */
  replaceQuery: (patch: WorkspaceQueryPatch) => void;
};

const [RouteContext, useWorkspaceRoute] = createWorkspaceContext<WorkspaceRoute>("WorkspaceRoute");
export { useWorkspaceRoute };

// Writers start from the address bar rather than a rendered snapshot, so two updates in one
// event (a period and then a view, say) both land.
function currentQuery(): URLSearchParams {
  return new URLSearchParams(window.location.search);
}

export function RouteProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const router = useRouter();
  const view = viewFromPathname(pathname) ?? "overview";

  const query = searchParams.toString();
  // Filters share the query string; only a period change should yield a new period object.
  const periodKey = PERIOD_KEYS.map((key) => `${key}=${searchParams.get(key) ?? ""}`).join("&");
  const periodParam = useMemo(() => readPeriod(new URLSearchParams(periodKey)), [periodKey]);
  const filters = useMemo(() => readFilters(new URLSearchParams(query)), [query]);

  const hrefFor = useCallback(
    (target: WorkspaceView, patch?: WorkspaceQueryPatch) =>
      workspaceHref(target, new URLSearchParams(query), patch),
    [query],
  );
  const navigate = useCallback(
    (target: WorkspaceView, patch?: WorkspaceQueryPatch) => {
      router.push(workspaceHref(target, currentQuery(), patch));
    },
    [router],
  );
  const replaceQuery = useCallback((patch: WorkspaceQueryPatch) => {
    const href = patchedHref(window.location.pathname, currentQuery(), patch);
    window.history.replaceState(null, "", href);
  }, []);

  const value = useMemo(
    () => ({ view, periodParam, filters, hrefFor, navigate, replaceQuery }),
    [view, periodParam, filters, hrefFor, navigate, replaceQuery],
  );
  return <RouteContext value={value}>{children}</RouteContext>;
}

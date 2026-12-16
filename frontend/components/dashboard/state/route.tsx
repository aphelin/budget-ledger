"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import type { PeriodSelection } from "@/lib/ledger";
import type { WorkspaceView } from "../types";
import {
  CLEARED_FILTERS,
  PERIOD_KEYS,
  SEARCH_VIEW,
  applyQueryPatch,
  patchedHref,
  readFilters,
  readPeriod,
  viewFromPathname,
  viewOwnQuery,
  workspaceHref,
  type RememberedQueries,
  type WorkspaceFilters,
  type WorkspaceQueryPatch,
} from "../workspace-url";
import { createWorkspaceContext } from "./context";

export type WorkspaceRoute = {
  view: WorkspaceView;
  /** The period in the URL; null means the ledger's current month. */
  periodParam: PeriodSelection | null;
  /** The filters in the URL; the search text comes from useWorkspaceSearch. */
  filters: Omit<WorkspaceFilters, "searchQuery">;
  hrefFor: (view: WorkspaceView, patch?: WorkspaceQueryPatch) => string;
  /** Opens a view as a new history entry. */
  navigate: (view: WorkspaceView, patch?: WorkspaceQueryPatch) => void;
  /** Updates the query string in place, without a server round trip. */
  replaceQuery: (patch: WorkspaceQueryPatch) => void;
  /** Drops every view's filters, the remembered ones included. */
  clearFilters: () => void;
};

export type WorkspaceSearch = {
  /** What the search box shows; the URL's q follows it once typing pauses. */
  searchText: string;
  setSearchText: (next: string) => void;
};

const [RouteContext, useWorkspaceRoute] = createWorkspaceContext<WorkspaceRoute>("WorkspaceRoute");
const [SearchContext, useWorkspaceSearch] =
  createWorkspaceContext<WorkspaceSearch>("WorkspaceSearch");
export { useWorkspaceRoute, useWorkspaceSearch };

// Next applies a URL change in a transition, so a box that read its text back from the URL
// would drop keystrokes and move the caret. The box keeps its own text and the URL catches up
// after a pause, which also keeps history writes far below the browsers' rate limits.
const SEARCH_URL_DELAY_MS = 300;

// Writers start from the address bar rather than a rendered snapshot, so two updates in one
// event (a period and then a view, say) both land.
function currentQuery(): URLSearchParams {
  return new URLSearchParams(window.location.search);
}

function writeQuery(patch: WorkspaceQueryPatch) {
  window.history.replaceState(null, "", patchedHref(window.location.pathname, currentQuery(), patch));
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
  const { category, entryFilter, docStatusFilter } = readFilters(searchParams);
  const filters = useMemo(
    () => ({ category, entryFilter, docStatusFilter }),
    [category, entryFilter, docStatusFilter],
  );

  const [searchText, setSearchTextNow] = useState(() => readFilters(searchParams).searchQuery);
  const searchWriteRef = useRef<number | undefined>(undefined);
  const [remembered, setRemembered] = useState<RememberedQueries>({});

  // A q set by anything but typing shows in the box at once.
  const followSearch = useCallback((patch: WorkspaceQueryPatch) => {
    if (patch.searchQuery === undefined) return;
    window.clearTimeout(searchWriteRef.current);
    setSearchTextNow(patch.searchQuery);
  }, []);

  const setSearchText = useCallback((next: string) => {
    setSearchTextNow(next);
    window.clearTimeout(searchWriteRef.current);
    searchWriteRef.current = window.setTimeout(() => {
      // A navigation may have moved the address bar before its render dropped this write.
      if (viewFromPathname(window.location.pathname) === SEARCH_VIEW) {
        writeQuery({ searchQuery: next });
      }
    }, SEARCH_URL_DELAY_MS);
  }, []);

  // The current view's filters are in the URL; another view gets back the ones it was left with.
  const restoredFor = useCallback(
    (target: WorkspaceView) => (target === view ? undefined : remembered[target]),
    [view, remembered],
  );
  const hrefFor = useCallback(
    (target: WorkspaceView, patch?: WorkspaceQueryPatch) =>
      workspaceHref(target, new URLSearchParams(query), patch, restoredFor(target)),
    [query, restoredFor],
  );
  const navigate = useCallback(
    (target: WorkspaceView, patch: WorkspaceQueryPatch = {}) => {
      followSearch(patch);
      router.push(workspaceHref(target, currentQuery(), patch, restoredFor(target)));
    },
    [router, followSearch, restoredFor],
  );
  const replaceQuery = useCallback(
    (patch: WorkspaceQueryPatch) => {
      followSearch(patch);
      writeQuery(patch);
    },
    [followSearch],
  );
  const clearFilters = useCallback(() => {
    setRemembered({});
    replaceQuery(CLEARED_FILTERS);
  }, [replaceQuery]);

  // Leaving a view remembers its own filters, with the search as typed even if the URL has not
  // caught up yet; a write still pending would land on the next view's URL, so it is dropped.
  const visitRef = useRef({ view, query });
  useEffect(() => {
    const left = visitRef.current;
    visitRef.current = { view, query };
    if (left.view === view) return;
    window.clearTimeout(searchWriteRef.current);
    const params = applyQueryPatch(new URLSearchParams(left.query), { searchQuery: searchText });
    setRemembered((prev) => ({ ...prev, [left.view]: viewOwnQuery(left.view, params) }));
  }, [view, query, searchText]);

  // Back and Forward bring back the search their history entry was left with.
  useEffect(() => {
    function onPopState() {
      window.clearTimeout(searchWriteRef.current);
      if (viewFromPathname(window.location.pathname) === SEARCH_VIEW) {
        setSearchTextNow(readFilters(currentQuery()).searchQuery);
      }
    }
    window.addEventListener("popstate", onPopState);
    return () => {
      window.removeEventListener("popstate", onPopState);
      window.clearTimeout(searchWriteRef.current);
    };
  }, []);

  const value = useMemo(
    () => ({ view, periodParam, filters, hrefFor, navigate, replaceQuery, clearFilters }),
    [view, periodParam, filters, hrefFor, navigate, replaceQuery, clearFilters],
  );
  const search = useMemo(() => ({ searchText, setSearchText }), [searchText, setSearchText]);
  return (
    <RouteContext value={value}>
      <SearchContext value={search}>{children}</SearchContext>
    </RouteContext>
  );
}

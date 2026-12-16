import { ISO_DATE_RE, MONTH_RE } from "@/lib/formatters";
import type { LedgerDocument, PeriodSelection } from "@/lib/types";
import type { DocStatusFilter, EntryFilter, WorkspaceView } from "./types";

// Each view has its own path; the period and filters live in the query string so a refresh,
// a bookmark or the Back button lands on the same place.
const VIEW_PATHS: Record<WorkspaceView, string> = {
  overview: "/",
  budgets: "/budgets",
  subscriptions: "/subscriptions",
  transactions: "/transactions",
  documents: "/documents",
  copilot: "/copilot",
  settings: "/settings",
};

const ENTRY_FILTERS: readonly EntryFilter[] = ["expense", "income", "pending", "recurring"];
const DOC_STATUSES: readonly LedgerDocument["status"][] = ["pending", "approved", "rejected"];
export const PERIOD_KEYS = ["month", "from", "to", "start", "end"] as const;
const MAX_TEXT_PARAM = 200;

/** The view with the search box, which owns the q key. */
export const SEARCH_VIEW: WorkspaceView = "transactions";

/** Query keys that only mean something on one view; every other key follows the user around. */
const VIEW_ONLY_KEYS: Partial<Record<WorkspaceView, readonly string[]>> = {
  [SEARCH_VIEW]: ["show", "q"],
  documents: ["status"],
};

/** Each view's own filters as a query string, kept while the user is on another view. */
export type RememberedQueries = Partial<Record<WorkspaceView, string>>;

export type WorkspaceFilters = {
  category: string | null;
  entryFilter: EntryFilter;
  searchQuery: string;
  docStatusFilter: DocStatusFilter;
};

/** Changes to the query string; null removes a value. */
export type WorkspaceQueryPatch = {
  period?: PeriodSelection | null;
  category?: string | null;
  entryFilter?: EntryFilter;
  searchQuery?: string;
  docStatusFilter?: DocStatusFilter;
};

export function viewPath(view: WorkspaceView): string {
  return VIEW_PATHS[view];
}

export function viewFromPathname(pathname: string | null): WorkspaceView | null {
  if (pathname === null) return null;
  const clean = pathname.replace(/\/+$/, "") || "/";
  for (const [view, path] of Object.entries(VIEW_PATHS) as [WorkspaceView, string][]) {
    if (path === clean) return view;
  }
  return null;
}

export function readPeriod(params: URLSearchParams): PeriodSelection | null {
  const month = params.get("month");
  if (month && MONTH_RE.test(month)) return { mode: "month", month };
  const from = params.get("from");
  const to = params.get("to");
  if (from && to && MONTH_RE.test(from) && MONTH_RE.test(to)) {
    return { mode: "months", startMonth: from, endMonth: to };
  }
  const start = params.get("start");
  const end = params.get("end");
  if (start && end && ISO_DATE_RE.test(start) && ISO_DATE_RE.test(end)) {
    return { mode: "days", startDate: start, endDate: end };
  }
  return null;
}

function cleanText(value: string | null): string {
  return (value ?? "").slice(0, MAX_TEXT_PARAM);
}

export function readFilters(params: URLSearchParams): WorkspaceFilters {
  const category = cleanText(params.get("category")).trim();
  const show = params.get("show");
  const status = params.get("status");
  return {
    category: category || null,
    entryFilter: ENTRY_FILTERS.find((item) => item === show) ?? "all",
    searchQuery: cleanText(params.get("q")),
    docStatusFilter: DOC_STATUSES.find((item) => item === status) ?? "all",
  };
}

function setOrDelete(params: URLSearchParams, key: string, value: string | null) {
  if (value) params.set(key, value);
  else params.delete(key);
}

export function applyQueryPatch(base: URLSearchParams, patch: WorkspaceQueryPatch): URLSearchParams {
  const params = new URLSearchParams(base);
  if (patch.period !== undefined) {
    for (const key of PERIOD_KEYS) params.delete(key);
    const period = patch.period;
    if (period?.mode === "month") {
      params.set("month", period.month);
    } else if (period?.mode === "months") {
      params.set("from", period.startMonth);
      params.set("to", period.endMonth);
    } else if (period?.mode === "days") {
      params.set("start", period.startDate);
      params.set("end", period.endDate);
    }
  }
  if (patch.category !== undefined) setOrDelete(params, "category", patch.category);
  if (patch.entryFilter !== undefined) {
    setOrDelete(params, "show", patch.entryFilter === "all" ? null : patch.entryFilter);
  }
  if (patch.searchQuery !== undefined) setOrDelete(params, "q", patch.searchQuery);
  if (patch.docStatusFilter !== undefined) {
    setOrDelete(params, "status", patch.docStatusFilter === "all" ? null : patch.docStatusFilter);
  }
  return params;
}

function withQuery(path: string, params: URLSearchParams): string {
  const query = params.toString();
  return query ? `${path}?${query}` : path;
}

/** The filters in a URL that belong to one view, to bring back when the user returns to it. */
export function viewOwnQuery(view: WorkspaceView, params: URLSearchParams): string {
  const own = new URLSearchParams();
  for (const key of VIEW_ONLY_KEYS[view] ?? []) {
    const value = params.get(key);
    if (value) own.set(key, value);
  }
  return own.toString();
}

/**
 * The URL of a view that keeps the shared period and category and drops other views' filters.
 * `restored` replaces the view's own filters with the ones it had when the user left it.
 */
export function workspaceHref(
  view: WorkspaceView,
  current: URLSearchParams,
  patch: WorkspaceQueryPatch = {},
  restored?: string,
): string {
  const params = new URLSearchParams(current);
  for (const [owner, keys] of Object.entries(VIEW_ONLY_KEYS) as [WorkspaceView, string[]][]) {
    if (owner === view && restored === undefined) continue;
    for (const key of keys) params.delete(key);
  }
  for (const [key, value] of new URLSearchParams(restored)) params.set(key, value);
  return withQuery(viewPath(view), applyQueryPatch(params, patch));
}

/** The same path with an updated query string, for history.replaceState. */
export function patchedHref(
  pathname: string,
  current: URLSearchParams,
  patch: WorkspaceQueryPatch,
): string {
  return withQuery(pathname, applyQueryPatch(current, patch));
}

/** Filters belong to one account; the period and view do not. */
export const CLEARED_FILTERS: WorkspaceQueryPatch = {
  category: null,
  entryFilter: "all",
  searchQuery: "",
  docStatusFilter: "all",
};

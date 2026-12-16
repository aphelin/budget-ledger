import { describe, expect, it } from "vitest";

import {
  CLEARED_FILTERS,
  applyQueryPatch,
  patchedHref,
  readFilters,
  readPeriod,
  viewFromPathname,
  viewOwnQuery,
  viewPath,
  workspaceHref,
} from "@/components/dashboard/workspace-url";

const query = (text: string) => new URLSearchParams(text);

describe("view paths", () => {
  it("gives each of the seven views its own path", () => {
    const views = ["overview", "budgets", "subscriptions", "transactions", "documents", "copilot", "settings"] as const;
    const paths = views.map(viewPath);
    expect(new Set(paths).size).toBe(7);
    for (const view of views) expect(viewFromPathname(viewPath(view))).toBe(view);
  });

  it("reads a trailing slash and rejects other paths", () => {
    expect(viewFromPathname("/budgets/")).toBe("budgets");
    expect(viewFromPathname("/")).toBe("overview");
    expect(viewFromPathname("/welcome")).toBeNull();
    expect(viewFromPathname(null)).toBeNull();
  });
});

describe("period in the query string", () => {
  it("reads a month, a month range and a day range", () => {
    expect(readPeriod(query("month=2026-03"))).toEqual({ mode: "month", month: "2026-03" });
    expect(readPeriod(query("from=2026-01&to=2026-03"))).toEqual({
      mode: "months",
      startMonth: "2026-01",
      endMonth: "2026-03",
    });
    expect(readPeriod(query("start=2026-01-05&end=2026-02-10"))).toEqual({
      mode: "days",
      startDate: "2026-01-05",
      endDate: "2026-02-10",
    });
  });

  it("falls back to the default period for missing or malformed values", () => {
    expect(readPeriod(query(""))).toBeNull();
    expect(readPeriod(query("month=2026-13"))).toBeNull();
    expect(readPeriod(query("from=2026-01"))).toBeNull();
    expect(readPeriod(query("start=2026-02-30x&end=2026-03-01"))).toBeNull();
  });

  it("writes one period form and drops the others", () => {
    const next = applyQueryPatch(query("from=2026-01&to=2026-03&q=rent"), {
      period: { mode: "month", month: "2026-05" },
    });
    expect(next.toString()).toBe("q=rent&month=2026-05");
    expect(applyQueryPatch(next, { period: null }).toString()).toBe("q=rent");
  });

  it("round-trips every period form", () => {
    for (const period of [
      { mode: "month", month: "2026-05" },
      { mode: "months", startMonth: "2025-11", endMonth: "2026-02" },
      { mode: "days", startDate: "2026-02-03", endDate: "2026-02-17" },
    ] as const) {
      expect(readPeriod(applyQueryPatch(query(""), { period }))).toEqual(period);
    }
  });
});

describe("filters in the query string", () => {
  it("reads known filters and ignores unknown values", () => {
    expect(readFilters(query("category=groceries&show=pending&q=shell&status=approved"))).toEqual({
      category: "groceries",
      entryFilter: "pending",
      searchQuery: "shell",
      docStatusFilter: "approved",
    });
    expect(readFilters(query("show=everything&status=lost&category=%20"))).toEqual({
      category: null,
      entryFilter: "all",
      searchQuery: "",
      docStatusFilter: "all",
    });
  });

  it("leaves defaults out of the URL", () => {
    const next = applyQueryPatch(query("show=income&status=pending&q=x&category=rent"), {
      entryFilter: "all",
      docStatusFilter: "all",
      searchQuery: "",
      category: null,
    });
    expect(next.toString()).toBe("");
  });

  it("drops only filters when the account changes", () => {
    const current = query("month=2026-03&category=rent&show=income&q=x&status=pending");
    expect(applyQueryPatch(current, CLEARED_FILTERS).toString()).toBe("month=2026-03");
  });
});

describe("links between views", () => {
  const current = query("month=2026-03&category=groceries&show=expense&q=shell&status=pending");

  it("keeps the period and category and drops other views' filters", () => {
    expect(workspaceHref("budgets", current)).toBe("/budgets?month=2026-03&category=groceries");
    expect(workspaceHref("overview", current)).toBe("/?month=2026-03&category=groceries");
  });

  it("keeps a view's own filters on its link", () => {
    expect(workspaceHref("transactions", current)).toBe(
      "/transactions?month=2026-03&category=groceries&show=expense&q=shell",
    );
    expect(workspaceHref("documents", current)).toBe(
      "/documents?month=2026-03&category=groceries&status=pending",
    );
  });

  it("applies a patch on the way, as for Transactions, March 2026, Groceries", () => {
    expect(
      workspaceHref("transactions", query(""), {
        period: { mode: "month", month: "2026-03" },
        category: "groceries",
      }),
    ).toBe("/transactions?month=2026-03&category=groceries");
  });

  it("brings back the filters a view was left with", () => {
    const onOverview = query("month=2026-04&category=groceries");
    expect(workspaceHref("transactions", onOverview, {}, "show=income&q=netflix")).toBe(
      "/transactions?month=2026-04&category=groceries&show=income&q=netflix",
    );
    expect(workspaceHref("documents", onOverview, {}, "status=pending")).toBe(
      "/documents?month=2026-04&category=groceries&status=pending",
    );
  });

  it("lets a patch override a remembered filter", () => {
    expect(
      workspaceHref("transactions", query("month=2026-04"), { entryFilter: "expense" }, "show=income&q=rent"),
    ).toBe("/transactions?month=2026-04&show=expense&q=rent");
  });

  it("replaces stray filters with the remembered ones, which may be none", () => {
    expect(workspaceHref("transactions", query("q=old&show=pending"), {}, "")).toBe("/transactions");
    expect(workspaceHref("transactions", query("q=old"), {}, "q=new")).toBe("/transactions?q=new");
  });

  it("remembers only the view's own filters", () => {
    const url = query("month=2026-03&category=rent&show=expense&q=shell&status=pending");
    expect(viewOwnQuery("transactions", url)).toBe("show=expense&q=shell");
    expect(viewOwnQuery("documents", url)).toBe("status=pending");
    expect(viewOwnQuery("overview", url)).toBe("");
  });

  it("patches the current path for in-place updates", () => {
    expect(patchedHref("/transactions", query("month=2026-03"), { searchQuery: "rent" })).toBe(
      "/transactions?month=2026-03&q=rent",
    );
    expect(patchedHref("/", query("q=x"), { searchQuery: "" })).toBe("/");
  });
});

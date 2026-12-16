// @vitest-environment jsdom
import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", async () => (await import("./support/lagging-router")).navigationMock);

import {
  RouteProvider,
  useWorkspaceRoute,
  useWorkspaceSearch,
  type WorkspaceRoute,
  type WorkspaceSearch,
} from "@/components/dashboard/state/route";
import { startRouterAt, stopRouter } from "./support/lagging-router";

let latest: { route: WorkspaceRoute; search: WorkspaceSearch };

function Probe() {
  latest = { route: useWorkspaceRoute(), search: useWorkspaceSearch() };
  return null;
}

function openAt(url: string) {
  startRouterAt(url);
  render(
    <RouteProvider>
      <Probe />
    </RouteProvider>,
  );
}

async function settle() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1_000);
  });
}

async function go(...args: Parameters<WorkspaceRoute["navigate"]>) {
  act(() => latest.route.navigate(...args));
  await settle();
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
});

afterEach(() => {
  cleanup();
  stopRouter();
  vi.useRealTimers();
});

describe("remembered view filters", () => {
  it("restore the documents status after a visit elsewhere", async () => {
    openAt("/documents?month=2026-12&status=pending");
    await go("overview");

    expect(latest.route.hrefFor("documents")).toBe("/documents?month=2026-12&status=pending");
    await go("documents");
    expect(window.location.search).toBe("?month=2026-12&status=pending");
    expect(latest.route.filters.docStatusFilter).toBe("pending");
  });

  it("give way to a patch, which also sets the search box", async () => {
    openAt("/transactions?show=income&q=rent");
    await go("budgets");

    act(() => latest.route.navigate("transactions", { entryFilter: "expense", searchQuery: "fuel" }));
    expect(latest.search.searchText).toBe("fuel");
    await settle();
    expect(window.location.search).toBe("?show=expense&q=fuel");
  });

  it("are forgotten when the account changes", async () => {
    openAt("/transactions?category=rent&show=income&q=rent");
    await go("documents", { docStatusFilter: "rejected" });
    await go("overview");

    act(() => latest.route.clearFilters());
    await settle();

    expect(latest.search.searchText).toBe("");
    expect(latest.route.hrefFor("transactions")).toBe("/transactions");
    expect(latest.route.hrefFor("documents")).toBe("/documents");
  });
});

describe("search text and history", () => {
  it("follows Back to the search an older entry holds", async () => {
    openAt("/transactions?q=gas");
    await go("overview");
    await go("transactions");
    act(() => latest.search.setSearchText("water"));
    await settle();
    expect(window.location.search).toBe("?q=water");

    await act(async () => {
      window.history.go(-2);
      await vi.advanceTimersByTimeAsync(1_000);
    });

    expect(window.location.search).toBe("?q=gas");
    expect(latest.search.searchText).toBe("gas");
  });
});

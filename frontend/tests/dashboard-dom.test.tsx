// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", async () => (await import("./support/lagging-router")).navigationMock);
vi.mock("next/link", async () => ({ default: (await import("./support/lagging-router")).MockLink }));

import { Dashboard } from "@/components/dashboard";
import { TransactionsScreen } from "@/components/dashboard/screens";
import { useWorkspaceRoute } from "@/components/dashboard/state/route";
import type { AuthUser } from "@/lib/types";
import { startRouterAt, stopRouter } from "./support/lagging-router";

const GUEST: AuthUser = { id: "u1", email: "demo@example.com", name: "Guest", is_guest: true };
const ANA: AuthUser = { id: "u2", email: "ana@example.com", name: "Ana", is_guest: false };

function CurrentView() {
  const { view } = useWorkspaceRoute();
  return view === "transactions" ? <TransactionsScreen /> : <p>{view}</p>;
}

function workspace(user: AuthUser) {
  return (
    <Dashboard authUser={user} initialMonth="2026-12">
      <CurrentView />
    </Dashboard>
  );
}

function openAt(url: string, user: AuthUser = GUEST) {
  startRouterAt(url);
  return render(workspace(user));
}

function searchBox(): HTMLInputElement {
  return screen.getByRole("searchbox", { name: "Search entries" });
}

/** Types as a fast keyboard does: each key lands on whatever the box holds at that moment. */
function typeQuickly(input: HTMLInputElement, text: string) {
  for (const key of text) fireEvent.change(input, { target: { value: input.value + key } });
}

function sideLink(label: string): HTMLAnchorElement {
  const nav = screen.getByRole("navigation", { name: "Primary views" });
  // A count badge follows some labels.
  return within(nav).getByRole("link", { name: new RegExp(`^${label}\\d*$`) });
}

async function settle() {
  await act(async () => {
    vi.advanceTimersByTime(1_000);
  });
}

function addressBar(): URLSearchParams {
  return new URLSearchParams(window.location.search);
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  // Data requests stay in flight; these tests are about the shell and the URL.
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});

afterEach(() => {
  cleanup();
  stopRouter();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("transactions search box", () => {
  it("keeps every key typed faster than the router updates", async () => {
    openAt("/transactions?month=2026-12");
    const input = searchBox();

    typeQuickly(input, "electricity bill");
    expect(input.value).toBe("electricity bill");

    await settle();
    expect(input.value).toBe("electricity bill");
    expect(addressBar().get("q")).toBe("electricity bill");
  });

  it("leaves the caret where the user typed", async () => {
    openAt("/transactions?month=2026-12");
    const input = searchBox();
    typeQuickly(input, "netflix");
    await settle();

    fireEvent.change(input, { target: { value: "netXflix" } });
    // Where a browser leaves the caret after inserting X at position 3.
    input.setSelectionRange(4, 4);
    await settle();

    expect(input.value).toBe("netXflix");
    expect(input.selectionStart).toBe(4);
  });

  it("writes the URL once typing pauses", async () => {
    openAt("/transactions?month=2026-12");
    const replaceState = vi.spyOn(window.history, "replaceState");

    typeQuickly(searchBox(), "rent");
    expect(addressBar().get("q")).toBeNull();

    await settle();
    expect(addressBar().get("q")).toBe("rent");
    expect(replaceState).toHaveBeenCalledTimes(1);
  });
});

describe("view filters across the sidebar", () => {
  it("come back when the user returns to the view", async () => {
    openAt("/transactions?month=2026-12&show=expense");
    typeQuickly(searchBox(), "netflix");
    await settle();

    fireEvent.click(sideLink("Overview"));
    await settle();
    expect(window.location.pathname).toBe("/");
    expect(addressBar().toString()).toBe("month=2026-12");

    expect(sideLink("Transactions").getAttribute("href")).toBe(
      "/transactions?month=2026-12&show=expense&q=netflix",
    );
    fireEvent.click(sideLink("Transactions"));
    await settle();
    expect(searchBox().value).toBe("netflix");
    expect(addressBar().get("show")).toBe("expense");
  });

  it("keep a search typed just before leaving, without writing it to the next view", async () => {
    openAt("/transactions?month=2026-12");
    typeQuickly(searchBox(), "rent");

    fireEvent.click(sideLink("Overview"));
    await settle();

    expect(addressBar().get("q")).toBeNull();
    expect(sideLink("Transactions").getAttribute("href")).toBe("/transactions?month=2026-12&q=rent");
  });
});

describe("switching account", () => {
  it("keeps the layout and drops the previous account's filters", async () => {
    const view = openAt("/transactions?month=2026-12&category=rent&show=expense");
    typeQuickly(searchBox(), "netflix");
    fireEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    await settle();
    const frame = view.container.querySelector(".app-frame");
    expect(frame?.classList.contains("is-sidebar-collapsed")).toBe(true);

    view.rerender(workspace(ANA));
    await settle();

    expect(view.container.querySelector(".app-frame")?.classList).toContain("is-sidebar-collapsed");
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toBeTruthy();
    expect(window.location.pathname).toBe("/transactions");
    expect(addressBar().toString()).toBe("month=2026-12");
    expect(searchBox().value).toBe("");
  });
});

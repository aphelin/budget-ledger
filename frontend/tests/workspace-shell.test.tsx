import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const navigation = vi.hoisted(() => ({ pathname: "/", search: "" }));

vi.mock("next/navigation", () => ({
  usePathname: () => navigation.pathname,
  useSearchParams: () => new URLSearchParams(navigation.search),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
}));

import { Dashboard } from "@/components/dashboard";

const GUEST = { id: "u1", email: "demo@example.com", name: "Guest", is_guest: true };

function renderAt(pathname: string, search: string, initialMonth = "2026-12") {
  navigation.pathname = pathname;
  navigation.search = search;
  return renderToStaticMarkup(
    <Dashboard authUser={GUEST} initialMonth={initialMonth}>
      <p>view</p>
    </Dashboard>,
  );
}

function linkTo(markup: string, href: string): string {
  const escaped = href.replace(/[?&]/g, (c) => (c === "&" ? "&amp;" : "\\?"));
  const match = markup.match(new RegExp(`<a[^>]*href="${escaped}"[^>]*>`));
  if (!match) throw new Error(`No link to ${href}`);
  return match[0];
}

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("workspace navigation", () => {
  it("links every view from the sidebar and marks the current one", () => {
    const markup = renderAt("/transactions", "month=2026-03&category=groceries&show=expense");
    expect(linkTo(markup, "/transactions?month=2026-03&category=groceries&show=expense")).toContain(
      'aria-current="page"',
    );
    expect(linkTo(markup, "/budgets?month=2026-03&category=groceries")).not.toContain("aria-current");
    for (const path of ["/", "/subscriptions", "/documents", "/copilot", "/settings"]) {
      linkTo(markup, `${path}?month=2026-03&category=groceries`);
    }
    expect(markup).toContain(">Transactions</h1>");
  });

  it("shows the period from the URL", () => {
    expect(renderAt("/budgets", "month=2026-03")).toContain("March 2026");
  });

  // The default month is read at fixed points, not from the wall clock on every render, so an
  // open dashboard does not jump to a new month by itself.
  it("renders the default month it was given rather than the current clock", () => {
    vi.setSystemTime(new Date("2027-01-01T00:30:00Z"));
    const markup = renderAt("/", "", "2026-12");
    expect(markup).toContain("December 2026");
    expect(markup).not.toContain("January 2027");
  });
});

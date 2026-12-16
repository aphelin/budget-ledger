import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type Formatters = typeof import("@/lib/formatters");

// Each test starts from a module that has not heard from GET /api/meta yet.
async function freshFormatters(): Promise<Formatters> {
  vi.resetModules();
  return import("@/lib/formatters");
}

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("ledger clock", () => {
  it("uses the browser's date until the ledger's date is known", async () => {
    const { localMonth, todayIso } = await freshFormatters();
    vi.setSystemTime(new Date(2026, 11, 16, 9, 30));
    expect(todayIso()).toBe("2026-12-16");
    expect(localMonth()).toBe("2026-12");
  });

  it("follows the ledger's date and timezone once meta reports them", async () => {
    const { localMonth, periodBounds, syncLedgerClock, todayIso } = await freshFormatters();
    // 23:30 UTC on Dec 31 is already Jan 1 in Tbilisi (UTC+4), whatever the browser's zone.
    vi.setSystemTime(new Date("2026-12-31T23:30:00Z"));
    syncLedgerClock("2027-01-01", "Asia/Tbilisi");
    expect(todayIso()).toBe("2027-01-01");
    expect(localMonth()).toBe("2027-01");
    expect(periodBounds({ mode: "month", month: "" }).month).toBe("2027-01");
  });

  it("rolls over at midnight in the ledger's timezone", async () => {
    const { syncLedgerClock, todayIso } = await freshFormatters();
    vi.setSystemTime(new Date("2026-12-16T19:00:00Z"));
    syncLedgerClock("2026-12-16", "Asia/Tbilisi");
    vi.setSystemTime(new Date("2026-12-16T19:59:00Z"));
    expect(todayIso()).toBe("2026-12-16");
    vi.setSystemTime(new Date("2026-12-16T20:01:00Z"));
    expect(todayIso()).toBe("2026-12-17");
  });

  it("trusts the server's date over a skewed browser clock", async () => {
    const { syncLedgerClock, todayIso } = await freshFormatters();
    vi.setSystemTime(new Date("2026-12-14T12:00:00Z"));
    syncLedgerClock("2026-12-16", "UTC");
    expect(todayIso()).toBe("2026-12-16");
    vi.setSystemTime(new Date("2026-12-15T12:00:00Z"));
    expect(todayIso()).toBe("2026-12-17");
  });

  it("keeps the server's date when the browser does not know the timezone", async () => {
    const { syncLedgerClock, todayIso } = await freshFormatters();
    vi.setSystemTime(new Date("2026-12-16T12:00:00Z"));
    syncLedgerClock("2026-12-16", "Mars/Olympus_Mons");
    expect(todayIso()).toBe("2026-12-16");
  });

  // The server read its clock before midnight and the answer arrived after it.
  it("does not mistake a midnight during the request for clock skew", async () => {
    const { localMonth, syncLedgerClock, todayIso } = await freshFormatters();
    const requestedAt = new Date("2026-12-31T23:59:59.900Z");
    vi.setSystemTime(new Date("2027-01-01T00:00:00.200Z"));
    syncLedgerClock("2026-12-31", "UTC", requestedAt);
    vi.setSystemTime(new Date("2027-01-01T15:00:00Z"));
    expect(todayIso()).toBe("2027-01-01");
    expect(localMonth()).toBe("2027-01");
  });

  it("still corrects real skew when the request time is known", async () => {
    const { syncLedgerClock, todayIso } = await freshFormatters();
    vi.setSystemTime(new Date("2026-12-14T12:00:00Z"));
    syncLedgerClock("2026-12-16", "UTC", new Date("2026-12-14T11:59:59Z"));
    expect(todayIso()).toBe("2026-12-16");
  });

  it("ignores a malformed date", async () => {
    const { syncLedgerClock, todayIso } = await freshFormatters();
    vi.setSystemTime(new Date(2026, 11, 16, 9, 30));
    syncLedgerClock("16/12/2026", "UTC");
    expect(todayIso()).toBe("2026-12-16");
  });
});

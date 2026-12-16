import { afterEach, describe, expect, it, vi } from "vitest";

import {
  formatCents,
  localMonth,
  money,
  monthBounds,
  monthLabel,
  netCash,
  normalizeAmountInput,
  parseChatConfirmationIntent,
  periodBounds,
  shiftIsoDate,
  shiftMonth,
  shiftPeriod,
  shortDate,
  toCents,
  todayIso,
  totalUnpaid,
} from "@/lib/formatters";

afterEach(() => {
  vi.useRealTimers();
});

describe("money", () => {
  it("formats two-decimal currencies with cents", () => {
    expect(money("1234.5", "USD")).toBe("$1,234.50");
    expect(money("120", "eur")).toBe("€120.00");
  });

  it("formats zero-decimal currencies without fractional units", () => {
    expect(money("1492.54", "JPY")).toBe("¥1,493");
    expect(money("1492", "JPY")).toBe("¥1,492");
    expect(money("15000", "KRW")).toBe("₩15,000");
  });

  it("keeps non-numeric or unknown values readable", () => {
    expect(money(null, "USD")).toBe("—");
    expect(money("  ", "USD")).toBe("—");
    expect(money("12.00", null)).toBe("12.00");
    expect(money("abc", "USD")).toBe("abc USD");
    expect(money("12.00", "usdollar")).toBe("12.00 USDOLLAR");
  });
});

describe("integer cents", () => {
  it("parses decimal strings into integer cents without float drift", () => {
    expect(toCents("0.1")).toBe(10);
    expect(toCents("19.99")).toBe(1999);
    expect(toCents("-4.05")).toBe(-405);
    expect(toCents("1492")).toBe(149200);
    expect(toCents("1.234")).toBe(0);
    expect(toCents(null)).toBe(0);
  });

  it("formats cents in the currency's minor units", () => {
    expect(formatCents(149254, "JPY")).toBe("¥1,493");
    expect(formatCents(149200, "JPY")).toBe("¥1,492");
    expect(formatCents(1999, "USD")).toBe("$19.99");
  });

  it("sums zero-decimal amounts exactly", () => {
    expect(netCash("3000", "1250", "JPY")).toEqual({
      formatted: "+¥1,750",
      absFormatted: "¥1,750",
      sign: "positive",
    });
    expect(totalUnpaid("100", "250", "KRW").formatted).toBe("₩350");
  });
});

describe("normalizeAmountInput", () => {
  it.each([
    ["1,234.56", "1234.56"],
    ["1.234,56", "1234.56"],
    ["12,5", "12.5"],
    ["€ 1 000", "1000"],
    ["", null],
  ])("normalizes %j to %j", (raw, expected) => {
    expect(normalizeAmountInput(raw)).toBe(expected);
  });
});

describe("date helpers", () => {
  it("shifts months across year boundaries", () => {
    expect(shiftMonth("2026-12", 1)).toBe("2027-01");
    expect(shiftMonth("2026-01", -1)).toBe("2025-12");
  });

  it("shifts ISO dates across month ends", () => {
    expect(shiftIsoDate("2026-02-28", 1)).toBe("2026-03-01");
    expect(shiftIsoDate("2024-02-28", 1)).toBe("2024-02-29");
    expect(shiftIsoDate("2026-01-01", -1)).toBe("2025-12-31");
  });

  it("computes month bounds including leap years", () => {
    expect(monthBounds("2024-02")).toEqual({ startDate: "2024-02-01", endDate: "2024-02-29" });
    expect(monthBounds("2026-11")).toEqual({ startDate: "2026-11-01", endDate: "2026-11-30" });
  });

  it("labels months and short dates in UTC", () => {
    expect(monthLabel("2026-05")).toBe("May 2026");
    expect(monthLabel("not-a-month")).toBe("not-a-month");
    expect(shortDate("2026-05-08")).toBe("May 08");
    expect(shortDate(null)).toBe("—");
  });

  it("describes month, month-range and day-range periods", () => {
    expect(periodBounds({ mode: "month", month: "2026-05" })).toEqual({
      month: "2026-05",
      startDate: "2026-05-01",
      endDate: "2026-05-31",
      label: "May 2026",
      isRange: false,
    });
    expect(periodBounds({ mode: "months", startMonth: "2026-11", endMonth: "2026-09" })).toEqual({
      month: "2026-11",
      startDate: "2026-09-01",
      endDate: "2026-11-30",
      label: "Sep – Nov 2026",
      isRange: true,
    });
    expect(
      periodBounds({ mode: "days", startDate: "2025-12-30", endDate: "2026-01-02" }).label,
    ).toBe("Dec 30, 2025 – Jan 02, 2026");
  });

  it("steps a period by its own length", () => {
    expect(shiftPeriod({ mode: "months", startMonth: "2026-01", endMonth: "2026-03" }, 1)).toEqual({
      mode: "months",
      startMonth: "2026-04",
      endMonth: "2026-06",
    });
    expect(shiftPeriod({ mode: "days", startDate: "2026-05-01", endDate: "2026-05-07" }, -1)).toEqual(
      { mode: "days", startDate: "2026-04-24", endDate: "2026-04-30" },
    );
  });

  it("uses the local calendar for today", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 11, 16, 9, 30));
    expect(todayIso()).toBe("2026-12-16");
    expect(localMonth()).toBe("2026-12");
  });
});

describe("parseChatConfirmationIntent", () => {
  it.each(["yes", "Yes!", "y", "yep", "yeah", "sure", "ok", "OK.", "okay", "do it", "confirm", "yes, save it", "apply"])(
    "treats %j as a confirmation",
    (reply) => {
      expect(parseChatConfirmationIntent(reply)).toBe("confirm");
    },
  );

  it.each(["no", "Nope.", "cancel", "skip it", "don't save"])("treats %j as a rejection", (reply) => {
    expect(parseChatConfirmationIntent(reply)).toBe("reject");
  });

  it.each(["yes but change the amount to 20", "what about fuel?", "yesterday", ""])(
    "leaves %j to the Copilot",
    (reply) => {
      expect(parseChatConfirmationIntent(reply)).toBeNull();
    },
  );
});

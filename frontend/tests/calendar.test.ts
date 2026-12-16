import { afterEach, describe, expect, it, vi } from "vitest";

import { WEEKDAYS, buildCalendarDays, utcIsoDate } from "@/lib/calendar";

afterEach(() => {
  vi.useRealTimers();
});

describe("utcIsoDate", () => {
  it("formats the UTC calendar day with zero padding", () => {
    expect(utcIsoDate(new Date(Date.UTC(2026, 0, 5)))).toBe("2026-01-05");
    expect(utcIsoDate(new Date("2026-12-31T23:59:59Z"))).toBe("2026-12-31");
  });

  it("follows Date.UTC's rollover past the end of a month", () => {
    expect(utcIsoDate(new Date(Date.UTC(2026, 11, 32)))).toBe("2027-01-01");
    expect(utcIsoDate(new Date(Date.UTC(2028, 1, 29)))).toBe("2028-02-29");
  });
});

describe("buildCalendarDays", () => {
  it("pads a month to whole Monday-first weeks with the neighbouring days", () => {
    const cells = buildCalendarDays("2026-12");
    expect(cells).toHaveLength(35);
    expect(cells[0]).toEqual({ iso: "2026-11-30", day: 30, outside: true });
    expect(cells[1]).toEqual({ iso: "2026-12-01", day: 1, outside: false });
    expect(cells[31]).toEqual({ iso: "2026-12-31", day: 31, outside: false });
    expect(cells.at(-1)).toEqual({ iso: "2027-01-03", day: 3, outside: true });
    expect(cells.filter((cell) => !cell.outside)).toHaveLength(31);
  });

  it("needs no padding when a month fills its weeks exactly", () => {
    const cells = buildCalendarDays("2027-02");
    expect(cells).toHaveLength(28);
    expect(cells[0].iso).toBe("2027-02-01");
    expect(cells.at(-1)?.iso).toBe("2027-02-28");
    expect(cells.some((cell) => cell.outside)).toBe(false);
  });

  it("includes the leap day", () => {
    const inside = buildCalendarDays("2028-02").filter((cell) => !cell.outside);
    expect(inside).toHaveLength(29);
    expect(inside.at(-1)?.iso).toBe("2028-02-29");
  });

  it("shows January of the current year for an unreadable month", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-16T12:00:00"));
    const cells = buildCalendarDays("");
    expect(cells[0].iso).toBe("2025-12-29");
    expect(cells.find((cell) => !cell.outside)?.iso).toBe("2026-01-01");
  });

  it("lines every row up with the weekday headings", () => {
    expect(WEEKDAYS).toEqual(["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]);
    const mondays = buildCalendarDays("2026-12").filter((_, index) => index % WEEKDAYS.length === 0);
    for (const cell of mondays) {
      expect(new Date(cell.iso + "T00:00:00Z").getUTCDay()).toBe(1);
    }
  });
});

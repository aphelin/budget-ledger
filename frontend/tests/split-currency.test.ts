import { describe, expect, it } from "vitest";

import { formatCents, money, splitCurrencyOptical } from "@/lib/ledger";

describe("splitCurrencyOptical", () => {
  it("splits the cents off a formatted amount", () => {
    expect(splitCurrencyOptical(money("1234.5", "USD"))).toEqual({ main: "$1,234", cents: ".50" });
    expect(splitCurrencyOptical(formatCents(-4200, "EUR"))).toEqual({ main: "-€42", cents: ".00" });
  });

  it("keeps a trailing currency code with the cents", () => {
    expect(splitCurrencyOptical("12.50 XYZ")).toEqual({ main: "12", cents: ".50 XYZ" });
  });

  it("leaves amounts without two-digit cents whole", () => {
    expect(splitCurrencyOptical(money("1492", "JPY"))).toEqual({ main: "¥1,492", cents: null });
    expect(splitCurrencyOptical(money("1.234", "KWD"))).toEqual({
      main: money("1.234", "KWD"),
      cents: null,
    });
    expect(splitCurrencyOptical("—")).toEqual({ main: "—", cents: null });
  });
});

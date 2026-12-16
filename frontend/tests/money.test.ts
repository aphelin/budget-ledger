import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import {
  DEFAULT_RATES_TO_USD,
  convertAmountClient,
  convertAmountClientStrict,
  convertDecimalAmountStrict,
  formatCurrencyValue,
  getUnitRateClientStrict,
} from "@/components/fx-converter";
import { formatFxAmount } from "@/lib/categories";
import {
  convertDecimal,
  currencyMinorUnits,
  parseDecimal,
  quantizeDecimal,
  unitRateMillionths,
} from "@/lib/money";

describe("currencyMinorUnits", () => {
  it("follows ISO 4217 exponents", () => {
    expect(currencyMinorUnits("JPY")).toBe(0);
    expect(currencyMinorUnits("krw")).toBe(0);
    expect(currencyMinorUnits("USD")).toBe(2);
    expect(currencyMinorUnits("HUF")).toBe(2);
    expect(currencyMinorUnits("KWD")).toBe(3);
    expect(currencyMinorUnits(null)).toBe(2);
  });
});

describe("parseDecimal and quantizeDecimal", () => {
  it("parses plain decimal strings exactly", () => {
    expect(parseDecimal("12.340")).toEqual({ units: 12340n, places: 3 });
    expect(parseDecimal("-0.5")).toEqual({ units: -5n, places: 1 });
    expect(parseDecimal(".5")).toEqual({ units: 5n, places: 1 });
    expect(parseDecimal("1e3")).toBeNull();
    expect(parseDecimal("")).toBeNull();
    expect(parseDecimal(".")).toBeNull();
  });

  it("rounds half away from zero like the API's quantize_money", () => {
    expect(quantizeDecimal("2.345", 2)).toBe("2.35");
    expect(quantizeDecimal("2.355", 2)).toBe("2.36");
    expect(quantizeDecimal("2.3449", 2)).toBe("2.34");
    expect(quantizeDecimal("-2.345", 2)).toBe("-2.35");
    expect(quantizeDecimal("1492.5", 0)).toBe("1493");
    expect(quantizeDecimal("1493.5", 0)).toBe("1494");
    expect(quantizeDecimal("7", 2)).toBe("7.00");
    expect(quantizeDecimal("0.004", 2)).toBe("0.00");
  });
});

describe("decimal FX conversion", () => {
  it("rounds the unit rate to six places half away from zero", () => {
    expect(unitRateMillionths(1.27, 1)).toBe(1_270_000n);
    expect(unitRateMillionths(1, 0.0067)).toBe(149_253_731n);
    expect(unitRateMillionths(0.00073, 1.08)).toBe(676n);
    expect(unitRateMillionths(0.000001, 2)).toBe(1n);
  });

  // Expected values come from backend/ledger/fx.py convert_amount.
  it.each([
    ["7.50", "GBP", "USD", "9.53"],
    ["550", "JPY", "USD", "3.69"],
    ["1250", "KRW", "EUR", "0.84"],
    ["349099.06", "USD", "AZN", "593468.70"],
  ])("converts %s %s to %s like the API (%s)", (amount, from, to, expected) => {
    expect(convertDecimalAmountStrict(amount, from, to, DEFAULT_RATES_TO_USD)).toBe(expected);
  });

  it("rounds into a zero-decimal currency to whole units", () => {
    expect(convertDecimal("10.00", 1, 0.0067, 0)).toBe("1493");
    expect(convertDecimalAmountStrict("10.00", "USD", "JPY")).toBe("1493");
  });

  it("only quantizes when the currencies match", () => {
    expect(convertDecimalAmountStrict("19.999", "EUR", "EUR")).toBe("20.00");
    expect(convertDecimalAmountStrict("1500.5", "JPY", "JPY")).toBe("1501");
  });

  it("rejects unsupported currencies and malformed amounts", () => {
    expect(convertDecimalAmountStrict("10", "XYZ", "USD")).toBeNull();
    expect(convertDecimalAmountStrict("ten", "EUR", "USD")).toBeNull();
  });

  it("keeps the numeric helpers consistent with the decimal path", () => {
    expect(convertAmountClientStrict(7.5, "GBP", "USD")).toBe(9.53);
    expect(convertAmountClientStrict(Number.NaN, "GBP", "USD")).toBeNull();
    expect(getUnitRateClientStrict("USD", "JPY")).toBe(149.253731);
    expect(getUnitRateClientStrict("USD", "USD")).toBe(1);
  });

  it("rounds once, straight to the target's minor units", () => {
    // Rounding to cents first would make this 5801.50 and then show ¥5,802.
    expect(convertAmountClient(3266.39, "INR", "JPY")).toBe(5801);
    expect(convertAmountClient(349099.06, "USD", "AZN")).toBe(593468.7);
  });
});

describe("currency display helpers", () => {
  it("formats FX amounts with the currency's minor units", () => {
    expect(formatFxAmount(1492.54, "JPY")).toBe("¥1,493 JPY");
    expect(formatFxAmount(100, "EUR")).toBe("€100.00 EUR");
    expect(formatCurrencyValue(1492.54, "JPY")).toBe("¥1,493");
    expect(formatCurrencyValue(12.5, "USD")).toBe("$12.50");
    expect(formatCurrencyValue(0.006712, "USD", 6)).toBe("$0.006712");
  });
});

const backendFx = fileURLToPath(new URL("../../backend/ledger/fx.py", import.meta.url));

describe.skipIf(!existsSync(backendFx))("parity with backend/ledger/fx.py", () => {
  const source = existsSync(backendFx) ? readFileSync(backendFx, "utf8") : "";

  it("uses the same reference rates", () => {
    const rates = Object.fromEntries(
      Array.from(source.matchAll(/"([A-Z]{3})": Decimal\("([\d.]+)"\)/g), ([, code, rate]) => [
        code,
        Number(rate),
      ]),
    );
    expect(rates).toEqual(DEFAULT_RATES_TO_USD);
  });

  it("uses the same minor units for every supported currency", () => {
    const table = /MINOR_UNITS: dict\[str, int\] = \{([^}]*)\}/.exec(source)?.[1] ?? "";
    const exceptions = Object.fromEntries(
      Array.from(table.matchAll(/"([A-Z]{3})": (\d+)/g), ([, code, units]) => [code, Number(units)]),
    );
    expect(Object.keys(exceptions).length).toBeGreaterThan(0);
    for (const code of Object.keys(DEFAULT_RATES_TO_USD)) {
      expect([code, currencyMinorUnits(code)]).toEqual([code, exceptions[code] ?? 2]);
    }
  });
});

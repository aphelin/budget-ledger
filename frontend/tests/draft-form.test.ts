import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SUPPORTED_CURRENCY_COUNT } from "@/components/fx-converter";
import { inferClientCategory } from "@/lib/categories";
import {
  ENTRY_CHECKS,
  billingAnchor,
  cadenceForPreset,
  draftFormValues,
  draftProblem,
  editDraft,
  fallbackCategory,
  formCurrency,
  fxPreview,
  initialDraftState,
  parseCadence,
  payloadAmount,
  pickCategory,
  presetForCadence,
  recurringDraft,
  toDraftPayload,
  type DraftFormValues,
} from "@/lib/draft-form";

const USD = { currency: "USD" };

function values(overrides: Partial<DraftFormValues> = {}): DraftFormValues {
  return {
    direction: "expense",
    status: "paid",
    amount: "42.50",
    currency: "USD",
    counterparty: "Shell Station",
    reference: "",
    category: "fuel",
    issuedOn: "2026-11-03",
    paidOn: "2026-11-04",
    description: "Fuel top-up",
    ...overrides,
  };
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-16T12:00:00"));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("defaults", () => {
  it("falls back to the server's category for each kind", () => {
    expect(fallbackCategory("expense", "entry")).toBe("other");
    expect(fallbackCategory("income", "entry")).toBe("income");
    expect(fallbackCategory("expense", "subscription")).toBe("software");
    expect(fallbackCategory("income", "subscription")).toBe("income");
    expect(fallbackCategory("", "subscription")).toBe("software");
  });

  it("uses the workspace currency for a blank currency", () => {
    expect(formCurrency(" eur ", "USD")).toBe("EUR");
    expect(formCurrency("", "gbp")).toBe("GBP");
    expect(formCurrency("", "")).toBe("USD");
  });

  it("maps a saved draft to form text and leaves missing fields blank", () => {
    expect(
      draftFormValues(
        {
          direction: "income",
          status: null,
          amount: "10",
          currency: null,
          issued_on: "2026-12-01",
        },
        "eur",
      ),
    ).toEqual({
      direction: "income",
      status: "",
      amount: "10",
      currency: "EUR",
      counterparty: "",
      reference: "",
      category: "",
      issuedOn: "2026-12-01",
      paidOn: "",
      description: "",
    });
    expect(draftFormValues(null, "USD").currency).toBe("USD");
  });
});

describe("initialDraftState", () => {
  it("keeps a saved category and never replaces it", () => {
    const state = initialDraftState(values({ category: "travel" }));
    expect(state).toMatchObject({
      category: "travel",
      categoryTouched: true,
      autoCategorized: false,
    });
    expect(editDraft(state, "counterparty", "Netflix").category).toBe("travel");
  });

  it("suggests a missing category from the counterparty and description", () => {
    const inferred = inferClientCategory("Shell Station", "Fuel top-up", "expense");
    expect(inferred).toBeTruthy();
    expect(initialDraftState(values({ category: "" }))).toMatchObject({
      category: inferred,
      categoryTouched: false,
      autoCategorized: true,
    });
  });

  it("leaves an unmatched category blank, or uses the kind's fallback", () => {
    const blank = values({ category: "", counterparty: "Zzqx", description: "Zzqx" });
    expect(initialDraftState(blank)).toMatchObject({ category: "", autoCategorized: false });
    expect(initialDraftState(blank, "entry").category).toBe("other");
    const income = initialDraftState({ ...blank, direction: "income" }, "subscription");
    expect(income.category).toBe("income");
  });
});

describe("editDraft", () => {
  it("follows the text until the user picks a category", () => {
    let state = initialDraftState(values({ category: "", counterparty: "", description: "" }));
    expect(state.category).toBe("");
    state = editDraft(state, "counterparty", "Shell Station");
    expect(state.category).toBe(inferClientCategory("Shell Station", "", "expense"));
    expect(state.autoCategorized).toBe(true);
    state = editDraft(state, "counterparty", "Zzqx");
    expect(state).toMatchObject({ category: "", autoCategorized: false });

    state = pickCategory(state, "travel");
    state = editDraft(state, "counterparty", "Shell Station");
    expect(state).toMatchObject({ category: "travel", categoryTouched: true });
  });

  it("returns an unmatched subscription to the fallback for its direction", () => {
    const blank = values({ category: "", counterparty: "", description: "" });
    let state = initialDraftState(blank, "subscription");
    expect(state.category).toBe("software");
    state = editDraft(state, "direction", "income", "subscription");
    expect(state.category).toBe("income");
  });

  it("hands the category back to inference when it is cleared", () => {
    const cleared = pickCategory(initialDraftState(values()), "");
    expect(cleared).toMatchObject({ category: "", categoryTouched: false, autoCategorized: false });
    expect(editDraft(cleared, "description", "Fuel").category).toBe(
      inferClientCategory("Shell Station", "Fuel", "expense"),
    );
  });

  it("fills a paid date from the issued date, else today", () => {
    const open = initialDraftState(values({ status: "open", paidOn: "" }));
    expect(editDraft(open, "status", "paid").paidOn).toBe("2026-11-03");
    expect(editDraft({ ...open, issuedOn: " " }, "status", "paid").paidOn).toBe("2026-12-16");
    const chosen = editDraft({ ...open, paidOn: "2026-11-09" }, "status", "paid");
    expect(chosen.paidOn).toBe("2026-11-09");
  });

  it("upper-cases the currency", () => {
    expect(editDraft(initialDraftState(values()), "currency", "eur").currency).toBe("EUR");
  });
});

describe("draftProblem", () => {
  const action = "saving to the ledger";

  it("passes a complete draft", () => {
    expect(draftProblem(values(), ENTRY_CHECKS, action, USD)).toBeNull();
    const open = values({ status: "open", paidOn: "" });
    expect(draftProblem(open, ENTRY_CHECKS, action, USD)).toBeNull();
  });

  it("reports the first failed check with the form's action", () => {
    const cases: [Partial<DraftFormValues>, string][] = [
      [{ direction: "" }, "Choose both direction and payment status"],
      [{ status: "" }, "Choose both direction and payment status"],
      [{ amount: "abc" }, "Enter a valid amount greater than zero"],
      [{ amount: "-5" }, "Enter a valid amount greater than zero"],
      [{ counterparty: "  " }, "Enter a counterparty name"],
      [{ issuedOn: "" }, "Choose an issued date"],
      [{ paidOn: "" }, "Choose a paid date"],
      [{ description: "" }, "Enter a description"],
      [{ amount: "", description: "" }, "Enter a valid amount greater than zero"],
    ];
    for (const [overrides, prompt] of cases) {
      expect(draftProblem(values(overrides), ENTRY_CHECKS, action, USD)).toBe(
        `${prompt} before saving to the ledger.`,
      );
    }
  });

  it("names an unsupported currency", () => {
    expect(draftProblem(values({ currency: "xyz" }), ENTRY_CHECKS, action, USD)).toBe(
      `XYZ is not in the ${SUPPORTED_CURRENCY_COUNT} supported FX currencies. ` +
        "Choose a supported currency before saving.",
    );
  });

  it("rejects an amount that rounds to zero in the currency", () => {
    const yen = values({ currency: "JPY", amount: "0.4" });
    expect(draftProblem(yen, ["amount"], "saving", USD)).toBe(
      "Enter a valid amount greater than zero before saving.",
    );
    expect(draftProblem(values({ amount: "0.004" }), ["amount"], "saving", USD)).not.toBeNull();
  });

  it("runs only the given checks, in the given order", () => {
    const plan = values({ direction: "", status: "", counterparty: "", amount: "" });
    expect(draftProblem(plan, ["counterparty", "amount"], "saving", USD)).toBe(
      "Enter a counterparty name before saving.",
    );
    const noDescription = values({ description: "" });
    expect(draftProblem(noDescription, ["amount", "currency"], "saving", USD)).toBeNull();
  });
});

describe("payloadAmount", () => {
  it("rounds half-up to the currency's minor unit, at most two decimals", () => {
    expect(payloadAmount("12.345", "USD")).toBe("12.35");
    expect(payloadAmount("12.344", "USD")).toBe("12.34");
    expect(payloadAmount("1,234.5", "EUR")).toBe("1234.50");
    expect(payloadAmount("12,5", "EUR")).toBe("12.50");
    expect(payloadAmount("1500.5", "JPY")).toBe("1501");
    expect(payloadAmount("1.2345", "KWD")).toBe("1.23");
  });

  it("returns null for anything that is not above zero", () => {
    for (const raw of ["", "abc", "-5", "0", "0.001", "1.2.3"]) {
      expect(payloadAmount(raw, "USD")).toBeNull();
    }
  });
});

describe("toDraftPayload", () => {
  it("trims text, sends blanks as null and normalizes amount and currency", () => {
    expect(
      toDraftPayload(
        values({ amount: "1,234.567", currency: "eur", reference: "  ", category: " fuel " }),
        USD,
      ),
    ).toEqual({
      direction: "expense",
      status: "paid",
      counterparty: "Shell Station",
      reference: null,
      description: "Fuel top-up",
      category: "fuel",
      amount: "1234.57",
      currency: "EUR",
      issued_on: "2026-11-03",
      paid_on: "2026-11-04",
      evidence: null,
    });
  });

  it("drops the paid date of an open entry and blank choices", () => {
    const payload = toDraftPayload(values({ status: "open", direction: "", currency: "" }), {
      currency: "gbp",
    });
    expect(payload).toMatchObject({
      status: "open",
      direction: null,
      paid_on: null,
      currency: "GBP",
    });
  });
});

describe("fxPreview", () => {
  it("previews the workspace amount for another supported currency", () => {
    expect(fxPreview(values({ currency: "EUR" }), USD)).toMatch(/^€42\.50 EUR → \$\d+\.\d{2} USD$/);
  });

  it("stays hidden for the workspace currency, unsupported codes and bad amounts", () => {
    expect(fxPreview(values(), USD)).toBeNull();
    expect(fxPreview(values({ currency: "XYZ" }), USD)).toBeNull();
    expect(fxPreview(values({ currency: "EUR", amount: "0" }), USD)).toBeNull();
  });
});

describe("cadence helpers", () => {
  it("matches presets the form offers and falls back to custom", () => {
    const all = ["monthly", "quarterly", "yearly", "weekly", "daily", "custom"];
    expect(presetForCadence("month", 3, all)).toBe("quarterly");
    expect(presetForCadence("day", 1, all)).toBe("daily");
    expect(presetForCadence("day", 1, ["monthly", "custom"])).toBe("custom");
    expect(presetForCadence("month", 2, all)).toBe("custom");
    expect(cadenceForPreset("yearly")).toEqual({ unit: "year", interval: 1 });
    expect(cadenceForPreset("custom")).toBeNull();
  });

  it("clamps the cadence and keeps billing fields only where the unit uses them", () => {
    expect(parseCadence("month", "0", "40", "5")).toEqual({
      interval: 1,
      billingDay: 31,
      billingMonth: null,
    });
    expect(parseCadence("year", "2", "", "13")).toEqual({
      interval: 2,
      billingDay: null,
      billingMonth: 12,
    });
    expect(parseCadence("week", "abc", "3", "3")).toEqual({
      interval: 1,
      billingDay: null,
      billingMonth: null,
    });
  });

  it("reads the billing anchor from an ISO date", () => {
    expect(billingAnchor("2026-03-09")).toEqual({ day: 9, month: 3 });
    expect(billingAnchor("")).toBeNull();
  });

  it("builds the draft's recurrence, defaulting billing day and month to the anchor", () => {
    const anchor = "2026-03-09";
    expect(
      recurringDraft(true, "year", { interval: 1, billingDay: null, billingMonth: null }, anchor),
    ).toMatchObject({ is_recurring: true, cadence_unit: "year", billing_day: 9, billing_month: 3 });
    expect(
      recurringDraft(true, "week", { interval: 2, billingDay: 5, billingMonth: 4 }, anchor),
    ).toEqual({
      is_recurring: true,
      cadence_unit: "week",
      cadence_interval: 2,
      billing_day: null,
      billing_month: null,
    });
    expect(
      recurringDraft(false, "month", { interval: 1, billingDay: 5, billingMonth: null }, anchor),
    ).toEqual({
      is_recurring: false,
      cadence_unit: null,
      cadence_interval: null,
      billing_day: null,
      billing_month: null,
    });
  });
});

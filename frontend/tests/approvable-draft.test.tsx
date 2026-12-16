import { renderToStaticMarkup } from "react-dom/server";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";

import { ChatConfirmCard } from "@/components/dashboard/chat-cards";
import { inferredCategory } from "@/components/dashboard/chat-receipt-text";
import { getCategoryMeta, inferClientCategory } from "@/lib/categories";
import { buildApprovableDraft, fallbackCategory } from "@/lib/draft-form";
import { buildApprovableDraft as ledgerBuildApprovableDraft } from "@/lib/ledger";
import type { Draft, LedgerDocument } from "@/lib/types";

const noop = () => {};

const receipt: Draft = {
  direction: "expense",
  status: "paid",
  counterparty: "Shell Station",
  reference: " INV-1 ",
  description: "Fuel top-up",
  category: "fuel",
  amount: "42.50",
  currency: "EUR",
  issued_on: "2026-11-03",
  paid_on: "2026-11-04",
  evidence: null,
};

// Nothing in the counterparty or description matches a category.
const unmatched: Draft = {
  ...receipt,
  counterparty: "Zzqx Ltd",
  description: "Zzqx order",
  category: null,
};

function pending(draft: Draft | null): LedgerDocument {
  return {
    id: "doc-1",
    filename: "receipt.pdf",
    status: "pending",
    created_at: "2026-11-04T10:00:00Z",
    draft,
    source: null,
  };
}

// Copilot's "Confirm all" passes the chat's inferred category, as use-chat-receipts.ts does.
function confirmAll(draft: Draft, currency = "USD"): Draft | null {
  return buildApprovableDraft(pending(draft), currency, inferredCategory(draft));
}

// The card's category chip, as the server renderer escapes it.
function chip(label: string): string {
  return `<span>${label.replaceAll("&", "&amp;")}</span>`;
}

function renderCard(draft: Draft): string {
  return renderToStaticMarkup(
    <ChatConfirmCard
      msgId="m1"
      confirmation={{ document: pending(draft), status: "pending" }}
      currency="USD"
      activeMonth="2026-12"
      busy={false}
      onConfirm={async () => {}}
      onReject={async () => {}}
      onPreview={noop}
      onJumpToMonth={noop}
    />,
  );
}

beforeAll(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-16T12:00:00"));
  (globalThis as { document?: unknown }).document = { body: null };
});

afterAll(() => {
  vi.useRealTimers();
  delete (globalThis as { document?: unknown }).document;
});

describe("Confirm all and the chat card", () => {
  it.each([
    ["expense", "Other"],
    ["income", "Other Income"],
  ] as const)("save the category the card shows for an unmatched %s", (direction, label) => {
    const draft = { ...unmatched, direction };
    expect(inferClientCategory(draft.counterparty!, draft.description!, direction)).toBeNull();

    const saved = confirmAll(draft);
    expect(saved?.category).toBe(fallbackCategory(direction, "entry"));
    expect(getCategoryMeta(saved?.category, direction).label).toBe(label);
    expect(renderCard(draft)).toContain(chip(label));
  });

  it("keep an inferred category", () => {
    const draft = { ...receipt, category: null };
    const inferred = inferClientCategory("Shell Station", "Fuel top-up", "expense");
    expect(inferred).not.toBeNull();
    expect(confirmAll(draft)?.category).toBe(inferred);
    expect(renderCard(draft)).toContain(chip(getCategoryMeta(inferred, "expense").label));
  });
});

describe("buildApprovableDraft", () => {
  it("is what lib/ledger exports", () => {
    expect(ledgerBuildApprovableDraft).toBe(buildApprovableDraft);
  });

  it("builds the entry a reviewer would save", () => {
    expect(buildApprovableDraft(pending(receipt), "USD")).toEqual({
      direction: "expense",
      status: "paid",
      counterparty: "Shell Station",
      reference: "INV-1",
      description: "Fuel top-up",
      category: "fuel",
      amount: "42.50",
      currency: "EUR",
      issued_on: "2026-11-03",
      paid_on: "2026-11-04",
      evidence: null,
    });
  });

  it("sends the amount the API stores", () => {
    const usd = { ...receipt, currency: null };
    expect(buildApprovableDraft(pending({ ...usd, amount: "12.345" }), "usd")?.amount).toBe("12.35");
    expect(buildApprovableDraft(pending({ ...usd, amount: "1.234,5" }), "USD")?.amount).toBe(
      "1234.50",
    );
    expect(buildApprovableDraft(pending({ ...usd, amount: "1500.5" }), "JPY")?.amount).toBe("1501");
  });

  it("leaves a draft whose amount rounds to zero for review", () => {
    expect(buildApprovableDraft(pending({ ...receipt, amount: "0.001" }), "USD")).toBeNull();
    expect(buildApprovableDraft(pending({ ...receipt, amount: "0.4", currency: "JPY" }), "USD")).toBeNull();
  });

  it("fills dates, counterparty and description from each other", () => {
    const open = buildApprovableDraft(
      pending({ ...receipt, status: "open", counterparty: null, issued_on: null }),
      "USD",
    );
    expect(open).toMatchObject({
      counterparty: "Fuel top-up",
      description: "Fuel top-up",
      issued_on: "2026-11-04",
      paid_on: null,
    });
    const paid = buildApprovableDraft(pending({ ...receipt, paid_on: null, description: "" }), "USD");
    expect(paid).toMatchObject({ description: "Shell Station", paid_on: "2026-11-03" });
  });

  it("carries a recurring plan with default cadence", () => {
    const draft = { ...receipt, is_recurring: true, billing_day: 4 };
    expect(buildApprovableDraft(pending(draft), "USD")).toMatchObject({
      is_recurring: true,
      cadence_unit: "month",
      cadence_interval: 1,
      billing_day: 4,
      billing_month: null,
    });
  });

  it.each<[string, Partial<Draft> | null]>([
    ["no draft", null],
    ["no direction", { direction: null }],
    ["no status", { status: null }],
    ["no amount", { amount: null }],
    ["an unsupported currency", { currency: "XYZ" }],
    ["no dates", { issued_on: null, paid_on: null }],
    ["a malformed date", { issued_on: "2026-13-01" }],
    ["no counterparty or description", { counterparty: " ", description: null }],
  ])("needs a review for a draft with %s", (_, patch) => {
    const draft = patch === null ? null : { ...receipt, ...patch };
    expect(buildApprovableDraft(pending(draft), "USD")).toBeNull();
  });
});

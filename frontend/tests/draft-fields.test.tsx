import { renderToStaticMarkup } from "react-dom/server";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";

// The subscription drawer renders into a portal, which the server renderer cannot do.
vi.mock("react-dom", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react-dom")>();
  return { ...actual, createPortal: (node: unknown) => node };
});

import { ChatConfirmCard } from "@/components/dashboard/chat-cards";
import { DraftFields, type DraftFieldsProps } from "@/components/draft-fields";
import { EntryInspectorDrawer, ManualEntryDrawer } from "@/components/entry-drawer";
import { ReviewForm } from "@/components/review-form";
import { SubscriptionDrawer } from "@/components/subscriptions/subscription-drawer";
import { draftFormValues, useDraftForm } from "@/lib/draft-form";
import type { Draft, LedgerDocument, LedgerEntry } from "@/lib/types";

const noop = () => {};

const draft: Draft = {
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
};

function pendingDocument(id: string, docDraft: Draft | null): LedgerDocument {
  return {
    id,
    filename: id + ".pdf",
    status: "pending",
    created_at: "2026-11-04T10:00:00Z",
    draft: docDraft,
    source: null,
  };
}

const entry: LedgerEntry = { ...draft, id: "e1", document_id: "d1" };

// Text that opens each field label, in document order.
function fieldLabels(markup: string): string[] {
  return [...markup.matchAll(/<label[^>]*>(?:<span>)?([^<]+)/g)].map((match) => match[1]);
}

function inputTag(markup: string, name: string): string {
  const match = markup.match(new RegExp(`<input[^>]*name="${name}"[^>]*>`));
  if (!match) throw new Error(`No input named ${name}`);
  return match[0];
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

const ENTRY_LABELS = [
  "Direction",
  "Payment status",
  "Amount",
  "Currency",
  "Counterparty",
  "Reference",
  "Issued date",
  "Paid date",
  "Category",
  "Description",
];

describe("entry editors", () => {
  it("review form keeps its field order and per-document category id", () => {
    const markup = renderToStaticMarkup(
      <ReviewForm
        document={pendingDocument("doc-1", draft)}
        currency="USD"
        busy={false}
        onReview={noop}
      />,
    );
    expect(fieldLabels(markup).slice(0, ENTRY_LABELS.length)).toEqual(ENTRY_LABELS);
    expect(markup).toContain('id="category-input-doc-1"');
    expect(inputTag(markup, "description")).toContain('required=""');
    expect(markup).toContain("Base conversion");
  });

  it("review form asks for a direction the draft lacks", () => {
    const markup = renderToStaticMarkup(
      <ReviewForm
        document={pendingDocument("doc-2", { ...draft, direction: null })}
        currency="USD"
        busy={false}
        onReview={noop}
      />,
    );
    expect(markup).toContain("Choose direction");
  });

  it("inspector puts the category before the dates", () => {
    const markup = renderToStaticMarkup(
      <EntryInspectorDrawer
        documentId="d1"
        filename="receipt.pdf"
        entry={entry}
        initialTab="edit"
        currency="USD"
        onClose={noop}
      />,
    );
    expect(fieldLabels(markup)).toEqual([
      "Direction",
      "Payment status",
      "Amount",
      "Currency",
      "Counterparty",
      "Reference",
      "Category",
      "Issued date",
      "Paid date",
      "Description",
    ]);
  });

  it("inspector suggests a category for an entry saved without one", () => {
    const markup = renderToStaticMarkup(
      <EntryInspectorDrawer
        documentId="d1"
        filename="receipt.pdf"
        entry={{ ...entry, category: null }}
        initialTab="edit"
        currency="USD"
        onClose={noop}
      />,
    );
    expect(markup).toContain("Auto-suggested");
  });

  it("manual entry starts as a paid expense dated in the chosen month", () => {
    const markup = renderToStaticMarkup(
      <ManualEntryDrawer currency="usd" defaultMonth="2026-11" onClose={noop} onCreated={noop} />,
    );
    expect(fieldLabels(markup)).toEqual(ENTRY_LABELS);
    expect(inputTag(markup, "counterparty")).toContain('placeholder="Vendor or client name"');
    expect(markup).toContain('placeholder="e.g. groceries, fuel, software"');
    expect(markup.match(/2026-11-01/g)?.length).toBeGreaterThanOrEqual(2);
  });
});

describe("subscription drawer", () => {
  it("shares the counterparty, amount, currency, category and description fields", () => {
    const markup = renderToStaticMarkup(
      <SubscriptionDrawer open subscription={null} currency="USD" onClose={noop} onSaved={noop} />,
    );
    expect(fieldLabels(markup)).toEqual([
      "Counterparty / Service",
      "Amount",
      "Currency",
      "Direction",
      "Billing cadence",
      "Billing day of month (1–31)",
      "Start date",
      "End date (optional)",
      "Category",
      "Description",
      "Notes (optional)",
    ]);
    expect(markup).toMatch(/<label class="full-field">Counterparty \/ Service/);
    expect(inputTag(markup, "description")).not.toContain("required");
    expect(inputTag(markup, "description")).toContain('maxLength="1000"');
    expect(inputTag(markup, "category")).toContain('value="software"');
  });
});

describe("chat confirm card", () => {
  function renderCard(cardDraft: Draft) {
    return renderToStaticMarkup(
      <ChatConfirmCard
        msgId="m1"
        confirmation={{ document: pendingDocument("cdoc", cardDraft), status: "pending" }}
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

  it("shows the server's fallback category for a draft nothing matches", () => {
    const unknown = { ...draft, counterparty: "Zzqx", description: "Zzqx", category: null };
    expect(renderCard(unknown)).toContain("<span>Other</span>");
    expect(renderCard({ ...unknown, direction: "income" })).toContain("<span>Other Income</span>");
  });

  it("keeps a saved category", () => {
    expect(renderCard(draft)).toContain("Fuel &amp; Gas");
  });
});

describe("DraftFields compact layout", () => {
  function Compact(props: Omit<DraftFieldsProps, "form">) {
    const form = useDraftForm(draftFormValues(draft, "USD"), { currency: "USD" });
    return <DraftFields form={form} compact {...props} />;
  }

  it("renders the chat grid fields with their ids", () => {
    const markup = renderToStaticMarkup(
      <Compact
        fields={[
          "counterparty",
          "amount",
          "currency",
          "direction",
          "status",
          "category",
          "description",
        ]}
        fieldOptions={{ counterparty: { id: "cp-1" }, description: { id: "desc-1" } }}
      />,
    );
    expect(fieldLabels(markup)).toEqual(["Counterparty", "Amount", "Description"]);
    expect(markup).toContain(
      '<label class="chat-confirm-input-label is-wide"><span>Counterparty</span><input id="cp-1"',
    );
    expect(markup).toContain('id="desc-1"');
    expect(markup).toContain('class="fx-preview-pill is-compact is-wide"');
    expect(markup).not.toContain("Base conversion");
    expect(markup).not.toContain('required=""');
  });
});

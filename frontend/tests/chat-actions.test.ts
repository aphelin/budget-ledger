import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  appliedBatchToast,
  emptyBatchProgress,
  runActionBatch,
  syncMessagesWithBatch,
} from "@/components/dashboard/chat-actions";
import type { ChatMessage } from "@/components/dashboard/types";
import type { LedgerEntry, ProposedAction } from "@/lib/types";

function action(overrides: Partial<ProposedAction>): ProposedAction {
  return { action_type: "mark_paid", label: "Mark paid", ...overrides } as ProposedAction;
}

function entry(overrides: Partial<LedgerEntry>): LedgerEntry {
  return {
    id: "e1",
    document_id: "d1",
    direction: "expense",
    status: "open",
    counterparty: "Hetzner",
    reference: null,
    description: null,
    category: "cloud",
    amount: "58.60",
    currency: "EUR",
    issued_on: "2026-12-03",
    paid_on: null,
    evidence: null,
    ...overrides,
  };
}

let fetchMock: ReturnType<typeof vi.fn>;
const ctx = { activeCurrency: "USD", budgets: [], onBudgetsSaved: vi.fn() };

beforeEach(() => {
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("runActionBatch", () => {
  it("applies actions in order and records what changed", async () => {
    const paid = entry({ status: "paid", paid_on: "2026-12-10" });
    fetchMock
      .mockResolvedValueOnce(Response.json(paid))
      .mockResolvedValueOnce(Response.json({ deleted: true, entry_id: "e2" }));
    const progress = emptyBatchProgress();
    await runActionBatch(
      [
        action({ action_type: "mark_paid", entry_id: "e1", counterparty: "Hetzner", amount: "58.60", currency: "EUR" }),
        action({ action_type: "delete_entry", entry_id: "e2", counterparty: "Bolt", amount: "9.00" }),
      ],
      { ...ctx, paidDateOverride: "2026-12-10" },
      progress,
    );
    expect(progress.appliedCount).toBe(2);
    expect(progress.updatedEntries.get("e1")).toEqual(paid);
    expect(progress.updatedByDocId.get("d1")).toEqual(paid);
    expect(progress.deletedEntryIds.has("e2")).toBe(true);
    expect(progress.summaries[0]).toContain("as paid on 2026-12-10");
    const [firstUrl, firstInit] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(firstUrl).toBe("/api/entries/e1");
    expect(JSON.parse(String(firstInit.body))).toMatchObject({ status: "paid", paid_on: "2026-12-10" });
  });

  it("stops at the first failure and keeps the earlier progress", async () => {
    fetchMock
      .mockResolvedValueOnce(Response.json(entry({ status: "paid" })))
      .mockResolvedValueOnce(Response.json({ detail: "Entry not found." }, { status: 404 }));
    const progress = emptyBatchProgress();
    await expect(
      runActionBatch(
        [
          action({ action_type: "mark_paid", entry_id: "e1" }),
          action({ action_type: "mark_open", entry_id: "e9" }),
          action({ action_type: "delete_entry", entry_id: "e3" }),
        ],
        ctx,
        progress,
      ),
    ).rejects.toThrow("Entry not found.");
    expect(progress.appliedCount).toBe(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("saves budgets from the running list and reports them", async () => {
    const saved = [{ category: "groceries", monthly_limit: "400.00" }];
    fetchMock.mockResolvedValueOnce(Response.json({ budgets: saved }));
    const onBudgetsSaved = vi.fn();
    const progress = emptyBatchProgress();
    await runActionBatch(
      [action({ action_type: "set_budget", category: "Groceries", monthly_limit: "400" })],
      { ...ctx, budgets: [], onBudgetsSaved },
      progress,
    );
    expect(onBudgetsSaved).toHaveBeenCalledWith(saved);
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(init.method).toBe("PUT");
    expect(JSON.parse(String(init.body)).budgets[0].category).toBe("groceries");
  });

  it("refuses a budget in an unsupported currency before calling the API", async () => {
    await expect(
      runActionBatch(
        [action({ action_type: "set_budget", category: "rent", monthly_limit: "100", currency: "XYZ" })],
        ctx,
        emptyBatchProgress(),
      ),
    ).rejects.toThrow("XYZ is not in the");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("syncMessagesWithBatch", () => {
  it("updates receipt cards whose entry changed and leaves others alone", () => {
    const progress = emptyBatchProgress();
    const patched = entry({ status: "paid", paid_on: "2027-01-04" });
    progress.updatedEntries.set("e1", patched);
    progress.updatedByDocId.set("d1", patched);
    const card: ChatMessage = {
      id: "c1",
      role: "assistant",
      content: "",
      confirmation: {
        document: { id: "d1", filename: "f.txt", status: "approved", created_at: "", draft: null, source: null },
        status: "approved",
        savedMonth: "2026-12",
      },
    };
    const plain: ChatMessage = { id: "u1", role: "user", content: "hi" };
    const [nextCard, nextPlain] = syncMessagesWithBatch([card, plain], progress);
    expect(nextCard.confirmation?.savedMonth).toBe("2027-01");
    expect(nextCard.confirmation?.document.draft?.status).toBe("paid");
    expect(nextPlain).toBe(plain);
  });
});

describe("appliedBatchToast", () => {
  it("names destructive single-type batches", () => {
    expect(appliedBatchToast([action({ action_type: "delete_entry", counterparty: "Bolt" })], "USD")).toEqual({
      tone: "danger",
      title: "Entry deleted",
      description: "Bolt removed from your ledger.",
    });
    expect(
      appliedBatchToast(
        [action({ action_type: "delete_entry" }), action({ action_type: "delete_entry" })],
        "USD",
      ).title,
    ).toBe("Deleted 2 entries");
  });

  it("falls back to a generic summary for mixed batches", () => {
    expect(
      appliedBatchToast(
        [action({ action_type: "mark_paid" }), action({ action_type: "set_budget" })],
        "USD",
      ),
    ).toEqual({
      tone: "success",
      title: "Applied 2 updates",
      description: "Your ledger entries and budgets are up to date.",
    });
  });
});

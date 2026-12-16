import { describe, expect, it } from "vitest";

import {
  BUDGETS_NOT_LOADED,
  applyBudgetLimit,
  budgetsBlockBatch,
  chatHistory,
  routeChatReply,
  supersedePendingBatches,
  syncSummaryEntriesWithMutations,
} from "@/components/dashboard/helpers";
import type { ChatMessage } from "@/components/dashboard/types";
import type { LedgerEntry, Overview, ProposedAction } from "@/lib/types";

function entry(overrides: Partial<LedgerEntry>): LedgerEntry {
  return {
    id: "e",
    document_id: "d",
    direction: "expense",
    status: "paid",
    counterparty: "Vendor",
    reference: null,
    description: null,
    category: "software",
    amount: "10.00",
    currency: "USD",
    issued_on: "2026-11-02",
    paid_on: "2026-11-02",
    evidence: null,
    ...overrides,
  } as LedgerEntry;
}

function novemberCard(entries: LedgerEntry[]): Overview {
  return {
    month: "2026-11",
    start_date: "2026-11-01",
    end_date: "2026-11-30",
    currency: "USD",
    income: "0.00",
    expenses: "0.00",
    open_income: "0.00",
    open_expenses: "0.00",
    entries,
  };
}

describe("syncSummaryEntriesWithMutations", () => {
  const paidInNovember = entry({ id: "a", amount: "40.00" });
  const paidInDecember = entry({
    id: "b",
    status: "paid",
    amount: "100.00",
    issued_on: "2026-11-20",
    paid_on: "2026-12-05",
  });

  it("keeps an invoice paid after the period end as open, like the server", () => {
    const edited = { ...paidInNovember, amount: "45.00" };
    const next = syncSummaryEntriesWithMutations(
      novemberCard([paidInNovember, paidInDecember]),
      new Map([["a", edited]]),
      new Set(),
    );
    expect(next.expenses).toBe("45.00");
    expect(next.open_expenses).toBe("100.00");
  });

  it("drops an entry that an edit moves out of the period", () => {
    const movedEarlier = { ...paidInNovember, issued_on: "2026-10-01", paid_on: "2026-10-15" };
    const next = syncSummaryEntriesWithMutations(
      novemberCard([paidInNovember, paidInDecember]),
      new Map([["a", movedEarlier]]),
      new Set(),
    );
    expect(next.entries.map((e) => e.id)).toEqual(["b"]);
    expect(next.expenses).toBe("0.00");
  });

  it("counts open income and deletions", () => {
    const openIncome = entry({ id: "c", direction: "income", status: "open", paid_on: null, amount: "250.00" });
    const next = syncSummaryEntriesWithMutations(
      novemberCard([paidInNovember, openIncome]),
      new Map(),
      new Set(["a"]),
    );
    expect(next).toMatchObject({ expenses: "0.00", open_income: "250.00", income: "0.00" });
  });

  it("uses the status rule for all-time cards", () => {
    const card = { ...novemberCard([paidInDecember]), all_time: true };
    const next = syncSummaryEntriesWithMutations(
      card,
      new Map([["b", { ...paidInDecember, amount: "120.00" }]]),
      new Set(),
    );
    expect(next.expenses).toBe("120.00");
    expect(next.open_expenses).toBe("0.00");
  });

  it("leaves untouched cards alone", () => {
    const card = novemberCard([paidInNovember]);
    expect(syncSummaryEntriesWithMutations(card, new Map([["zzz", paidInNovember]]), new Set())).toBe(card);
  });
});

describe("applyBudgetLimit", () => {
  it("refuses to build a replacement list before the saved budgets have loaded", () => {
    expect(() => applyBudgetLimit(null, "fuel", "200.00")).toThrow(BUDGETS_NOT_LOADED);
  });

  it("keeps every stored budget when one limit changes", () => {
    const stored = [
      { category: "fuel", monthly_limit: "150.00" },
      { category: "groceries", monthly_limit: "400.00" },
    ];
    expect(applyBudgetLimit(stored, " Fuel ", "200.00")).toEqual([
      { category: "fuel", monthly_limit: "200.00" },
      { category: "groceries", monthly_limit: "400.00" },
    ]);
    expect(applyBudgetLimit(stored, "Dining", "90.00")).toEqual([
      ...stored,
      { category: "dining", monthly_limit: "90.00" },
    ]);
  });
});

function action(overrides: Partial<ProposedAction>): ProposedAction {
  return { action_type: "set_budget", label: "Set fuel budget", ...overrides } as ProposedAction;
}

describe("budgetsBlockBatch", () => {
  const createEntry = action({ action_type: "create_entry", label: "Add coffee" });
  const setBudget = action({ category: "fuel", monthly_limit: "200.00" });

  it("holds back a whole batch that sets a budget before the budgets have loaded", () => {
    expect(budgetsBlockBatch(false, [createEntry, setBudget])).toBe(BUDGETS_NOT_LOADED);
    expect(budgetsBlockBatch(false, [setBudget])).toBe(BUDGETS_NOT_LOADED);
  });

  it("lets other batches through, and budget batches once the budgets are known", () => {
    expect(budgetsBlockBatch(false, [createEntry])).toBeNull();
    expect(budgetsBlockBatch(true, [createEntry, setBudget])).toBeNull();
  });
});

function proposal(actions: ProposedAction[], status: "pending" | "cancelled" = "pending"): ChatMessage {
  return {
    id: "m1",
    role: "assistant",
    content: 'Set fuel to $200? Click Confirm below or reply "yes".',
    actionBatch: { actions, status },
  };
}

describe("routeChatReply", () => {
  const single = proposal([action({ category: "fuel", monthly_limit: "200" })]);

  it("applies a single safe change on a plain yes", () => {
    expect(routeChatReply("yes", single)).toBe("apply");
    expect(routeChatReply("OK!", single)).toBe("apply");
  });

  it("cancels on a plain no", () => {
    expect(routeChatReply("no", single)).toBe("cancel");
  });

  it("still requires a click for destructive or multi-item batches", () => {
    expect(routeChatReply("yes", proposal([action({ action_type: "delete_entry" })]))).toBe(
      "click-required",
    );
    expect(routeChatReply("yes", proposal([action({}), action({ category: "dining" })]))).toBe(
      "click-required",
    );
  });

  it("points document drafts to their card", () => {
    const draftCard = {
      id: "m2",
      role: "assistant",
      content: "Save this receipt?",
      confirmation: { status: "pending" },
    } as ChatMessage;
    expect(routeChatReply("yes", draftCard)).toBe("review-card");
  });

  it("treats anything else as a new question", () => {
    expect(routeChatReply("yes please, and show fuel", single)).toBe("ask");
    expect(routeChatReply("yes", proposal([action({})], "cancelled"))).toBe("ask");
    expect(routeChatReply("yes", null)).toBe("ask");
  });
});

describe("pending proposals", () => {
  const pending = proposal([action({ category: "fuel", monthly_limit: "200" })]);

  it("stay pending in the history sent with an unrelated question", () => {
    const [turn] = chatHistory([pending]);
    expect(turn.content).toContain("[Proposed action (pending): type=set_budget");
  });

  it("are superseded only when a newer proposal arrives", () => {
    const [superseded] = supersedePendingBatches([pending]);
    expect(superseded.actionBatch?.status).toBe("cancelled");
    expect(pending.actionBatch?.status).toBe("pending");
  });
});

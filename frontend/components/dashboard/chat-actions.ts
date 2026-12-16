import {
  SUPPORTED_CURRENCY_COUNT,
  convertDecimalAmountStrict,
  isSupportedCurrency,
} from "../fx-converter";
import {
  api,
  apiDelete,
  apiPatch,
  apiPut,
  formatLongIsoDate,
  formatRateSuffix,
  json,
  money,
  normalizeAmountInput,
  todayIso,
  type BudgetList,
  type CategoryBudget,
  type LedgerEntry,
  type ProposedAction,
  type Subscription,
} from "@/lib/ledger";
import type { ToastOptions } from "../toast";
import { applyBudgetLimit, syncSummaryEntriesWithMutations } from "./helpers";
import type { ChatMessage } from "./types";

export type ActionBatchContext = {
  activeCurrency: string;
  fxRates?: Record<string, number>;
  budgets: CategoryBudget[] | null;
  paidDateOverride?: string;
  onBudgetsSaved: (budgets: CategoryBudget[]) => void;
};

/** What a batch changed so far; it stays meaningful when a later action fails. */
export type ActionBatchProgress = {
  appliedCount: number;
  summaries: string[];
  updatedEntries: Map<string, LedgerEntry>;
  updatedByDocId: Map<string, LedgerEntry>;
  deletedEntryIds: Set<string>;
};

export function emptyBatchProgress(): ActionBatchProgress {
  return {
    appliedCount: 0,
    summaries: [],
    updatedEntries: new Map(),
    updatedByDocId: new Map(),
    deletedEntryIds: new Set(),
  };
}

async function applyEntryChange(
  act: ProposedAction,
  entryId: string,
  ctx: ActionBatchContext,
  progress: ActionBatchProgress,
) {
  const resolvedPaidOn =
    act.action_type === "mark_paid"
      ? ctx.paidDateOverride || act.paid_on || todayIso()
      : act.action_type === "mark_open"
        ? null
        : (act.paid_on ?? null);
  const resolvedStatus =
    act.action_type === "mark_paid"
      ? "paid"
      : act.action_type === "mark_open"
        ? "open"
        : (act.status ?? "paid");
  const patched = await apiPatch<LedgerEntry>("/entries/" + encodeURIComponent(entryId), {
    direction: act.direction ?? "expense",
    status: resolvedStatus,
    counterparty: act.counterparty ?? null,
    reference: act.reference ?? null,
    description: act.description ?? null,
    category: act.category ?? null,
    amount: act.amount ?? null,
    currency: (act.currency ?? ctx.activeCurrency).toUpperCase(),
    issued_on: act.issued_on ?? todayIso(),
    paid_on: resolvedPaidOn,
    evidence: act.evidence ?? null,
  });
  progress.updatedEntries.set(entryId, patched);
  if (patched.document_id) progress.updatedByDocId.set(patched.document_id, patched);
  const cpLabel = act.counterparty || "Entry";
  const amtLabel = money(act.amount ?? null, act.currency ?? ctx.activeCurrency);
  if (act.action_type === "mark_paid") {
    progress.summaries.push(`marked **${cpLabel}** (${amtLabel}) as paid on ${resolvedPaidOn}`);
  } else if (act.action_type === "mark_open") {
    progress.summaries.push(`reopened **${cpLabel}** (${amtLabel}) as unpaid`);
  } else {
    progress.summaries.push(`updated **${cpLabel}** (${act.change_summary || amtLabel})`);
  }
}

async function applyBudgetChange(
  act: ProposedAction & { category: string; monthly_limit: string },
  ctx: ActionBatchContext,
  progress: ActionBatchProgress,
  runningBudgets: CategoryBudget[] | null,
): Promise<CategoryBudget[]> {
  const catKey = act.category.trim().toLowerCase();
  const normalizedLimit = normalizeAmountInput(act.monthly_limit) ?? act.monthly_limit;
  const rawNumeric = Number(normalizedLimit);
  if (!Number.isFinite(rawNumeric) || rawNumeric <= 0) {
    throw new Error(`Invalid monthly budget limit for ${catKey}.`);
  }
  const fromCurr = (act.currency ?? ctx.activeCurrency).trim().toUpperCase();
  const baseCurr = ctx.activeCurrency.trim().toUpperCase();
  if (!isSupportedCurrency(fromCurr, ctx.fxRates)) {
    throw new Error(
      `${fromCurr} is not in the ${SUPPORTED_CURRENCY_COUNT} supported FX currencies. Choose a supported currency for this budget.`,
    );
  }
  const nextLimit = convertDecimalAmountStrict(normalizedLimit, fromCurr, baseCurr, ctx.fxRates);
  if (nextLimit === null) {
    throw new Error(`Could not convert ${fromCurr} to ${baseCurr} for this budget.`);
  }
  const nextBudgets = applyBudgetLimit(runningBudgets, catKey, nextLimit);
  const updated = await apiPut<BudgetList>("/budgets", { budgets: nextBudgets });
  ctx.onBudgetsSaved(updated.budgets);
  const fxNote = fromCurr !== baseCurr ? ` (${money(normalizedLimit, fromCurr)})` : "";
  progress.summaries.push(
    `set **${catKey}** monthly budget to ${money(nextLimit, ctx.activeCurrency)}${fxNote}`,
  );
  return updated.budgets;
}

async function applySubscriptionChange(
  act: ProposedAction,
  subscriptionId: string,
  progress: ActionBatchProgress,
) {
  const path = "/subscriptions/" + encodeURIComponent(subscriptionId);
  if (act.action_type === "update_subscription") {
    const patchPayload: Record<string, unknown> = {};
    if (act.counterparty) patchPayload.counterparty = act.counterparty;
    if (act.description) patchPayload.description = act.description;
    if (act.category) patchPayload.category = act.category;
    if (act.direction) patchPayload.direction = act.direction;
    if (act.amount) patchPayload.amount = act.amount;
    if (act.currency) patchPayload.currency = act.currency.toUpperCase();
    if (act.cadence_unit) patchPayload.cadence_unit = act.cadence_unit;
    if (act.cadence_interval !== null && act.cadence_interval !== undefined) {
      patchPayload.cadence_interval = act.cadence_interval;
    }
    if (act.billing_day !== null && act.billing_day !== undefined) {
      patchPayload.billing_day = act.billing_day;
    }
    if (act.billing_month !== null && act.billing_month !== undefined) {
      patchPayload.billing_month = act.billing_month;
    }
    if (act.next_charge_on) patchPayload.next_charge_on = act.next_charge_on;
    if (act.subscription_status) patchPayload.status = act.subscription_status;
    const updated = await apiPatch<Subscription>(path, patchPayload);
    progress.summaries.push(
      `updated **${updated.counterparty}** to ${updated.cadence_label} (${money(updated.amount, updated.currency)}${formatRateSuffix(updated.cadence_unit, updated.cadence_interval)})`,
    );
  } else if (act.action_type === "pause_subscription") {
    const updated = await apiPatch<Subscription>(path, { status: "paused" });
    progress.summaries.push(`paused **${updated.counterparty}**`);
  } else if (act.action_type === "resume_subscription") {
    const updated = await apiPatch<Subscription>(path, {
      status: "active",
      ...(act.next_charge_on ? { next_charge_on: act.next_charge_on } : {}),
    });
    progress.summaries.push(
      `resumed **${updated.counterparty}** (next charge ${formatLongIsoDate(updated.next_charge_on)})`,
    );
  } else if (act.action_type === "cancel_subscription") {
    const updated = await apiPatch<Subscription>(path, { status: "cancelled" });
    progress.summaries.push(`cancelled **${updated.counterparty}** (past entries kept)`);
  } else if (act.action_type === "delete_subscription") {
    await apiDelete<{ deleted: boolean; subscription_id: string }>(path);
    progress.summaries.push(`deleted **${act.counterparty || "Subscription"}** subscription`);
  }
}

/**
 * Applies a confirmed Copilot proposal one action at a time and stops at the first failure,
 * leaving `progress` describing what was already applied.
 */
export async function runActionBatch(
  actions: readonly ProposedAction[],
  ctx: ActionBatchContext,
  progress: ActionBatchProgress,
): Promise<void> {
  let runningBudgets = ctx.budgets;
  for (let idx = 0; idx < actions.length; idx += 1) {
    const act = actions[idx];
    const type = act.action_type;
    if ((type === "mark_paid" || type === "mark_open" || type === "update_entry") && act.entry_id) {
      await applyEntryChange(act, act.entry_id, ctx, progress);
    } else if (type === "delete_entry" && act.entry_id) {
      await apiDelete<{ deleted: boolean; entry_id: string }>(
        "/entries/" + encodeURIComponent(act.entry_id),
      );
      progress.deletedEntryIds.add(act.entry_id);
      progress.summaries.push(
        `deleted **${act.counterparty || "Entry"}** (${money(act.amount ?? null, act.currency ?? ctx.activeCurrency)})`,
      );
    } else if (type === "create_entry") {
      await api<LedgerEntry>(
        "/entries",
        json({
          direction: act.direction ?? "expense",
          status: act.status ?? "paid",
          counterparty: act.counterparty ?? null,
          reference: act.reference ?? null,
          description: act.description ?? act.counterparty ?? "Manual entry",
          category: act.category ?? "other",
          amount: act.amount ?? null,
          currency: (act.currency ?? ctx.activeCurrency).toUpperCase(),
          issued_on: act.issued_on ?? todayIso(),
          paid_on: act.status === "open" ? null : (act.paid_on ?? act.issued_on ?? todayIso()),
          evidence: null,
        }),
      );
      progress.summaries.push(
        `added **${act.counterparty || "Manual entry"}** (${money(act.amount ?? null, act.currency ?? ctx.activeCurrency)})`,
      );
    } else if (type === "set_budget" && act.category && act.monthly_limit) {
      runningBudgets = await applyBudgetChange(
        { ...act, category: act.category, monthly_limit: act.monthly_limit },
        ctx,
        progress,
        runningBudgets,
      );
    } else if (type === "create_subscription") {
      const created = await api<Subscription>(
        "/subscriptions",
        json({
          counterparty: act.counterparty ?? act.description ?? "Subscription",
          description: act.description ?? act.counterparty ?? "Recurring subscription",
          category: act.category ?? (act.direction === "income" ? "revenue" : "software"),
          direction: act.direction ?? "expense",
          amount: act.amount ?? "0.00",
          currency: (act.currency ?? ctx.activeCurrency).toUpperCase(),
          cadence_unit: act.cadence_unit ?? "month",
          cadence_interval: act.cadence_interval ?? 1,
          billing_day: act.billing_day ?? null,
          billing_month: act.billing_month ?? null,
          start_on: act.start_on ?? act.issued_on ?? todayIso(),
          next_charge_on: act.next_charge_on ?? null,
        }),
      );
      progress.summaries.push(
        `scheduled **${created.counterparty}** (${money(created.amount, created.currency)}${formatRateSuffix(created.cadence_unit, created.cadence_interval)}, next charge ${formatLongIsoDate(created.next_charge_on)})`,
      );
    } else if (act.subscription_id) {
      await applySubscriptionChange(act, act.subscription_id, progress);
    }
    progress.appliedCount = idx + 1;
  }
}

/** Updates entries and receipt cards already shown in the chat after a batch changed them. */
export function syncMessagesWithBatch(
  list: ChatMessage[],
  progress: ActionBatchProgress,
): ChatMessage[] {
  const { updatedEntries, updatedByDocId, deletedEntryIds } = progress;
  if (updatedEntries.size === 0 && deletedEntryIds.size === 0) return list;
  return list.map((m) => {
    let nextMsg = m;
    if (nextMsg.data?.summary) {
      const nextSummary = syncSummaryEntriesWithMutations(
        nextMsg.data.summary,
        updatedEntries,
        deletedEntryIds,
      );
      if (nextSummary !== nextMsg.data.summary) {
        nextMsg = { ...nextMsg, data: { ...nextMsg.data, summary: nextSummary } };
      }
    }
    const patched = nextMsg.confirmation
      ? updatedByDocId.get(nextMsg.confirmation.document.id)
      : undefined;
    if (nextMsg.confirmation && patched) {
      const patchedMonth = (patched.paid_on ?? patched.issued_on)?.slice(0, 7) ?? null;
      nextMsg = {
        ...nextMsg,
        confirmation: {
          ...nextMsg.confirmation,
          savedMonth: patchedMonth ?? nextMsg.confirmation.savedMonth,
          document: {
            ...nextMsg.confirmation.document,
            draft: {
              direction: patched.direction,
              status: patched.status,
              counterparty: patched.counterparty,
              reference: patched.reference,
              description: patched.description,
              category: patched.category,
              amount: patched.amount,
              currency: patched.currency,
              issued_on: patched.issued_on,
              paid_on: patched.paid_on,
              evidence: patched.evidence,
            },
          },
        },
      };
    }
    return nextMsg;
  });
}

/** The toast for a batch that applied in full. */
export function appliedBatchToast(
  actions: readonly ProposedAction[],
  activeCurrency: string,
): ToastOptions {
  const first = actions[0];
  const firstType = first?.action_type;
  const allSameType = actions.every((a) => a.action_type === firstType);
  const many = actions.length > 1;
  const plan = first?.counterparty || "Plan";
  if (allSameType) {
    switch (firstType) {
      case "delete_entry":
        return {
          tone: "danger",
          title: many ? `Deleted ${actions.length} entries` : "Entry deleted",
          description: many
            ? `Removed ${actions.length} entries from your ledger.`
            : `${first?.counterparty || "Entry"} removed from your ledger.`,
        };
      case "delete_subscription":
        return {
          tone: "danger",
          title: "Subscription deleted",
          description: `${plan} removed. Past ledger entries were kept.`,
        };
      case "cancel_subscription":
        return {
          tone: "info",
          title: "Subscription cancelled",
          description: `${plan} stopped auto-billing.`,
        };
      case "pause_subscription":
        return {
          tone: "info",
          title: "Subscription paused",
          description: `${plan} is paused until resumed.`,
        };
      case "create_subscription":
        return {
          tone: "success",
          title: "Subscription scheduled",
          description: `${plan} · ${first?.cadence_label || "Recurring"}`,
        };
      case "update_subscription":
      case "resume_subscription":
        return {
          tone: "success",
          title: firstType === "resume_subscription" ? "Subscription resumed" : "Subscription updated",
          description: first?.label,
        };
      case "mark_paid":
        return {
          tone: "success",
          title: many ? `Marked ${actions.length} entries paid` : "Marked as paid",
          description: many
            ? "Updated your open balances and totals."
            : `${first?.counterparty || "Entry"} · ${money(first?.amount ?? null, first?.currency ?? activeCurrency)}`,
        };
      case "mark_open":
        return {
          tone: "success",
          title: many ? `Reopened ${actions.length} entries` : "Marked as open",
          description: many
            ? "Updated your open balances and totals."
            : `${first?.counterparty || "Entry"} reopened as unpaid.`,
        };
      case "set_budget":
        return {
          tone: "success",
          title: many ? `Updated ${actions.length} budgets` : "Budget updated",
          description: many
            ? `Saved monthly limits for ${actions.length} categories.`
            : first?.label,
        };
      case "create_entry":
        return {
          tone: "success",
          title: many ? `Added ${actions.length} entries` : "Entry added",
          description: many ? `Saved ${actions.length} new entries to your ledger.` : first?.label,
        };
    }
  }
  return {
    tone: "success",
    title: many ? `Applied ${actions.length} updates` : "Ledger updated",
    description: many ? "Your ledger entries and budgets are up to date." : first?.label,
  };
}

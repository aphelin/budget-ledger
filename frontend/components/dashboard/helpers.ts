import {
  getCategoryMeta,
  getMainCategoryFor,
  type CategoryMainItem,
} from "@/lib/categories";
import { convertAmountClientStrict } from "../fx-converter";
import type { GlassSelectOption } from "../glass-select";
import {
  entryBaseCents,
  money,
  monthLabel,
  normalizeAmountInput,
  shortDate,
  type LedgerDocument,
  type LedgerEntry,
  type MonthlyBreakdownItem,
  type Overview,
  type ProposedAction,
  type WorkspaceMeta,
} from "@/lib/ledger";
import type { AnswerTextBlock, ChatActionBatchState, WorkspaceView } from "./types";

export const monthPattern = /^\d{4}-(0[1-9]|1[0-2])$/;
export const PAGE_SIZE = 25;

export const DIRECTION_SELECT_OPTIONS: GlassSelectOption[] = [
  { value: "expense", label: "Expense", dotColor: "var(--dot-rose, #be123c)" },
  { value: "income", label: "Income", dotColor: "var(--dot-moss, #4d7c0f)" },
];

export const STATUS_SELECT_OPTIONS: GlassSelectOption[] = [
  { value: "paid", label: "Paid", dotColor: "var(--dot-moss, #4d7c0f)" },
  { value: "open", label: "Open", dotColor: "var(--dot-ochre, #b45309)" },
];

export const QUICK_PROMPTS = [
  "How much did I spend total on fuel?",
  "Where did most money go?",
  "Break down my spending by category",
  "Any unpaid bills?",
] as const;

export const WELCOME_STARTERS = [
  { title: "All-time fuel spend", prompt: "How much did I spend total on fuel?" },
  { title: "Top expenses", prompt: "Where did most money go?" },
  { title: "Category breakdown", prompt: "Break down my spending by category" },
  { title: "Pending bills", prompt: "Any unpaid bills?" },
] as const;

export const DOCUMENT_STATUS_LABELS: Record<LedgerDocument["status"], string> = {
  pending: "Pending review",
  approved: "Approved",
  rejected: "Rejected",
};

export const SORT_OPTIONS: GlassSelectOption[] = [
  { value: "newest", label: "Newest first", hint: "Latest date at top" },
  { value: "highest", label: "Highest amount", hint: "Largest amount first" },
  { value: "counterparty", label: "Counterparty (A to Z)", hint: "Alphabetical order" },
];

export const CHAT_CADENCE_OPTIONS: GlassSelectOption[] = [
  { value: "month:1", label: "Monthly" },
  { value: "month:3", label: "Every 3 months" },
  { value: "year:1", label: "Yearly" },
  { value: "week:1", label: "Weekly" },
];

export const ACTION_TYPE_META: Record<
  ProposedAction["action_type"],
  { pill: string; confirmLabel: string; toneClass: string }
> = {
  mark_paid: { pill: "Mark paid", confirmLabel: "Confirm & mark paid", toneClass: "is-moss" },
  mark_open: { pill: "Reopen", confirmLabel: "Confirm & reopen", toneClass: "is-amber" },
  update_entry: { pill: "Update entry", confirmLabel: "Confirm update", toneClass: "is-glacier" },
  delete_entry: { pill: "Delete entry", confirmLabel: "Confirm delete", toneClass: "is-danger" },
  create_entry: { pill: "Add entry", confirmLabel: "Confirm & add", toneClass: "is-moss" },
  set_budget: { pill: "Update budget", confirmLabel: "Confirm budget", toneClass: "is-glacier" },
  create_subscription: {
    pill: "New subscription",
    confirmLabel: "Confirm subscription",
    toneClass: "is-moss",
  },
  update_subscription: { pill: "Update plan", confirmLabel: "Confirm update", toneClass: "is-amber" },
  pause_subscription: { pill: "Pause plan", confirmLabel: "Confirm & pause", toneClass: "is-amber" },
  resume_subscription: {
    pill: "Resume plan",
    confirmLabel: "Confirm & resume",
    toneClass: "is-moss",
  },
  cancel_subscription: {
    pill: "Cancel plan",
    confirmLabel: "Confirm cancellation",
    toneClass: "is-danger",
  },
  delete_subscription: { pill: "Delete plan", confirmLabel: "Confirm delete", toneClass: "is-danger" },
};

export const DESTRUCTIVE_ACTION_TYPES = new Set<ProposedAction["action_type"]>([
  "delete_entry",
  "delete_subscription",
  "cancel_subscription",
]);

export function userInitials(name: string | null | undefined): string {
  const parts = (name ?? "")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (parts.length === 0) return "U";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

export function convertedBaseHint(
  entry: { amount: string | null; currency: string | null; base_amount?: string | null },
  baseCurrency: string,
  fxRates?: Record<string, number>,
): string | null {
  const entryCurr = entry.currency?.trim().toUpperCase() ?? "";
  const baseCurr = baseCurrency.trim().toUpperCase();
  if (!entryCurr || !baseCurr || entryCurr === baseCurr) return null;
  if (entry.base_amount && Number.isFinite(Number(entry.base_amount))) {
    return `≈ ${money(entry.base_amount, baseCurr)}`;
  }
  const normalized = entry.amount ? normalizeAmountInput(entry.amount) : null;
  const numeric = normalized ? Number(normalized) : Number.NaN;
  if (!Number.isFinite(numeric)) return null;
  const converted = convertAmountClientStrict(numeric, entryCurr, baseCurr, fxRates);
  if (converted === null) return null;
  return `≈ ${money(converted.toFixed(2), baseCurr)}`;
}

export function formatCardDate(iso: string | null): string {
  if (!iso) return "—";
  const clean = iso.trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(clean)) return shortDate(clean);
  const currentYear = String(new Date().getFullYear());
  const base = shortDate(clean);
  return clean.slice(0, 4) !== currentYear ? `${base}, ${clean.slice(0, 4)}` : base;
}

export function matchesCategoryFilter(
  entry: LedgerEntry,
  filterKey: string,
  taxonomy: readonly CategoryMainItem[],
): boolean {
  const target = filterKey.trim().toLowerCase();
  if (!target) return true;
  const entryCat = (
    entry.category?.trim() || (entry.direction === "income" ? "revenue" : "services")
  ).toLowerCase();
  if (entryCat === target) return true;
  const mainCat = getMainCategoryFor(entry.category, entry.direction, taxonomy);
  if (mainCat && mainCat.id.toLowerCase() === target) return true;
  const meta = getCategoryMeta(entry.category, entry.direction, taxonomy);
  if (meta.id.toLowerCase() === target || meta.mainId.toLowerCase() === target) return true;
  return false;
}

export function isPaidInPeriod(
  entry: LedgerEntry,
  endDate: string,
  fallbackMonth: string,
): boolean {
  if (entry.status !== "paid" || !entry.paid_on) return false;
  if (endDate) return entry.paid_on <= endDate;
  return entry.paid_on.slice(0, 7) <= fallbackMonth;
}

export function sanitizeHistoryField(value: string): string {
  return value
    .replace(/[\r\n]+/g, " ")
    .trim()
    .replace(/([\\|[\]])/g, "\\$1");
}

export function formatActionBatchForHistory(batch: ChatActionBatchState): string {
  const state = batch.status === "applying" ? "pending" : batch.status;
  return batch.actions
    .map((a) => {
      const fields = [
        `type=${sanitizeHistoryField(a.action_type)}`,
        a.counterparty ? `counterparty=${sanitizeHistoryField(a.counterparty)}` : null,
        a.amount ? `amount=${sanitizeHistoryField(a.amount)}` : null,
        a.currency ? `currency=${sanitizeHistoryField(a.currency)}` : null,
        a.category ? `category=${sanitizeHistoryField(a.category)}` : null,
        a.direction ? `direction=${sanitizeHistoryField(a.direction)}` : null,
        a.status ? `status=${sanitizeHistoryField(a.status)}` : null,
        a.issued_on ? `issued_on=${sanitizeHistoryField(a.issued_on)}` : null,
        a.paid_on ? `paid_on=${sanitizeHistoryField(a.paid_on)}` : null,
        a.description ? `description=${sanitizeHistoryField(a.description)}` : null,
        a.reference ? `reference=${sanitizeHistoryField(a.reference)}` : null,
        a.monthly_limit ? `monthly_limit=${sanitizeHistoryField(a.monthly_limit)}` : null,
        a.subscription_id ? `subscription_id=${sanitizeHistoryField(a.subscription_id)}` : null,
        a.cadence_label ? `cadence=${sanitizeHistoryField(a.cadence_label)}` : null,
        a.cadence_unit ? `cadence_unit=${sanitizeHistoryField(a.cadence_unit)}` : null,
        a.cadence_interval ? `cadence_interval=${a.cadence_interval}` : null,
        a.billing_day ? `billing_day=${a.billing_day}` : null,
        a.billing_month ? `billing_month=${a.billing_month}` : null,
        a.next_charge_on ? `next_charge_on=${sanitizeHistoryField(a.next_charge_on)}` : null,
        a.subscription_status
          ? `sub_status=${sanitizeHistoryField(a.subscription_status)}`
          : null,
      ]
        .filter(Boolean)
        .join(" | ");
      return `[Proposed action (${state}): ${fields}]`;
    })
    .join("\n");
}

export function deriveMonthlyBreakdown(summary: Overview): MonthlyBreakdownItem[] {
  if (summary.monthly_breakdown && summary.monthly_breakdown.length > 0) {
    return summary.monthly_breakdown;
  }
  if (!summary.all_time || summary.entries.length === 0) {
    return [];
  }
  const byMonth = new Map<
    string,
    { inCents: number; outCents: number; openInCents: number; openOutCents: number; count: number }
  >();
  for (const entry of summary.entries) {
    const rawDate = entry.paid_on ?? entry.issued_on ?? "";
    const key = rawDate.slice(0, 7);
    if (!monthPattern.test(key)) continue;
    const bucket = byMonth.get(key) ?? {
      inCents: 0,
      outCents: 0,
      openInCents: 0,
      openOutCents: 0,
      count: 0,
    };
    const cents = Math.max(0, entryBaseCents(entry));
    if (entry.status === "open") {
      if (entry.direction === "income") bucket.openInCents += cents;
      else bucket.openOutCents += cents;
    } else if (entry.direction === "income") {
      bucket.inCents += cents;
    } else {
      bucket.outCents += cents;
    }
    bucket.count += 1;
    byMonth.set(key, bucket);
  }
  return Array.from(byMonth.entries())
    .sort((a, b) => b[0].localeCompare(a[0]))
    .map(([monthKey, b]) => ({
      month: monthKey,
      label: monthLabel(monthKey),
      income: (b.inCents / 100).toFixed(2),
      expenses: (b.outCents / 100).toFixed(2),
      open_income: (b.openInCents / 100).toFixed(2),
      open_expenses: (b.openOutCents / 100).toFixed(2),
      count: b.count,
    }));
}

export function syncSummaryEntriesWithMutations(
  summary: Overview,
  updatedEntries: Map<string, LedgerEntry>,
  deletedEntryIds: Set<string>,
): Overview {
  if (updatedEntries.size === 0 && deletedEntryIds.size === 0) return summary;
  const affected = summary.entries.some(
    (item) => updatedEntries.has(item.id) || deletedEntryIds.has(item.id),
  );
  if (!affected) return summary;

  const nextEntries: LedgerEntry[] = [];
  for (const item of summary.entries) {
    if (deletedEntryIds.has(item.id)) continue;
    nextEntries.push(updatedEntries.get(item.id) ?? item);
  }

  let inCents = 0;
  let outCents = 0;
  let openInCents = 0;
  let openOutCents = 0;
  for (const entry of nextEntries) {
    const cents = Math.max(0, entryBaseCents(entry));
    if (entry.status === "open" || !entry.paid_on) {
      if (entry.direction === "income") openInCents += cents;
      else openOutCents += cents;
    } else if (entry.direction === "income") {
      inCents += cents;
    } else {
      outCents += cents;
    }
  }

  const nextSummary: Overview = {
    ...summary,
    income: (inCents / 100).toFixed(2),
    expenses: (outCents / 100).toFixed(2),
    open_income: (openInCents / 100).toFixed(2),
    open_expenses: (openOutCents / 100).toFixed(2),
    entries: nextEntries,
    monthly_breakdown: undefined,
  };

  if (summary.monthly_breakdown && summary.monthly_breakdown.length > 0) {
    nextSummary.monthly_breakdown = deriveMonthlyBreakdown({
      ...nextSummary,
      all_time: true,
    });
  }
  return nextSummary;
}

const INLINE_COLON_BULLET_RE = /:\s+([-*•])\s+(?=[A-Z0-9*$€£₾])/g;
const INLINE_MONTH_OR_DATE_BULLET_RE =
  /\s+-\s+(?=(?:\*\*)?(?:(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{4}|\d{4}-\d{2}(?:-\d{2})?)\b)/g;
const TRAILING_SECTION_HEAD_RE = /^(.+?(?:\.\s+|\d\s+))([A-Z][^:\n]{4,60}:)$/;

export function parseAnswerBlocks(raw: string): AnswerTextBlock[] {
  const normalized = raw
    .replace(/\r\n?/g, "\n")
    .replace(INLINE_COLON_BULLET_RE, ":\n$1 ")
    .replace(INLINE_MONTH_OR_DATE_BULLET_RE, "\n- ");

  const blocks: AnswerTextBlock[] = [];
  let paragraphLines: string[] = [];
  let listKind: "ul" | "ol" | null = null;
  let listItems: string[] = [];

  const flushParagraph = () => {
    if (paragraphLines.length > 0) {
      blocks.push({ kind: "paragraph", text: paragraphLines.join("\n") });
      paragraphLines = [];
    }
  };

  const flushList = () => {
    if (listKind && listItems.length > 0) {
      blocks.push({ kind: listKind, items: listItems });
      listKind = null;
      listItems = [];
    }
  };

  for (const rawLine of normalized.split("\n")) {
    const trimmed = rawLine.trim();
    if (!trimmed) {
      flushParagraph();
      flushList();
      continue;
    }

    const bulletMatch = trimmed.match(/^[-*•]\s+(.+)$/);
    if (bulletMatch) {
      flushParagraph();
      if (listKind && listKind !== "ul") flushList();
      listKind = "ul";
      const content = bulletMatch[1].trim();
      const splitHead = content.match(TRAILING_SECTION_HEAD_RE);
      if (splitHead) {
        listItems.push(splitHead[1].trim());
        flushList();
        paragraphLines.push(splitHead[2].trim());
      } else {
        listItems.push(content);
      }
      continue;
    }

    const orderedMatch = trimmed.match(/^\d+[.)]\s+(.+)$/);
    if (orderedMatch) {
      flushParagraph();
      if (listKind && listKind !== "ol") flushList();
      listKind = "ol";
      listItems.push(orderedMatch[1].trim());
      continue;
    }

    flushList();
    paragraphLines.push(trimmed);
  }

  flushParagraph();
  flushList();
  return blocks;
}

export function getViewTitle(activeView: WorkspaceView): string {
  switch (activeView) {
    case "overview":
      return "Monthly overview";
    case "budgets":
      return "Category budgets";
    case "subscriptions":
      return "Subscriptions";
    case "transactions":
      return "Transactions";
    case "documents":
      return "Document vault";
    case "settings":
      return "Settings";
    case "copilot":
      return "AI Copilot";
  }
}

export function getEngineInfo(meta: WorkspaceMeta | null): {
  engineLabel: string;
  engineModel: string;
  tokenUsed: number | null;
  tokenLimit: number | null;
  hasTokenMeter: boolean;
  tokenPct: number;
} {
  const engineLabel =
    meta?.provider === "cerebras"
      ? "Cloud · Cerebras"
      : meta?.provider === "ollama"
        ? "Local · Ollama"
        : meta?.provider === "openai"
          ? "Cloud · OpenAI"
          : meta?.provider === "anthropic"
            ? "Cloud · Anthropic"
            : "Local · Private";

  const engineModel =
    meta?.provider && meta.provider !== "fixture" && meta.model
      ? meta.model
      : "Local-first storage";

  const tokenUsed = meta?.cerebras_tokens_used ?? null;
  const tokenLimit = meta?.cerebras_token_limit ?? null;
  const hasTokenMeter =
    meta?.provider === "cerebras" &&
    tokenUsed !== null &&
    tokenLimit !== null &&
    tokenLimit > 0;
  const tokenPct = hasTokenMeter
    ? Math.min(100, Math.round((tokenUsed / tokenLimit) * 100))
    : 0;

  return { engineLabel, engineModel, tokenUsed, tokenLimit, hasTokenMeter, tokenPct };
}

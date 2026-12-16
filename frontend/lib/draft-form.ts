import { useCallback, useState } from "react";

import {
  SUPPORTED_CURRENCY_COUNT,
  convertAmountClientStrict,
  isSupportedCurrency,
} from "@/components/fx-converter";
import { formatFxAmount, inferClientCategory } from "./categories";
import { ISO_DATE_RE, normalizeAmountInput, todayIso } from "./formatters";
import { currencyMinorUnits, quantizeDecimal } from "./money";
import type { CadenceUnit, Draft, LedgerDocument } from "./types";

/** The editable text of a transaction draft, as its form fields hold it. */
export type DraftFormValues = {
  direction: "" | "income" | "expense";
  status: "" | "paid" | "open";
  amount: string;
  currency: string;
  counterparty: string;
  reference: string;
  category: string;
  issuedOn: string;
  paidOn: string;
  description: string;
};

export type DraftFormState = DraftFormValues & {
  /** The user chose the category, so edits to other fields leave it alone. */
  categoryTouched: boolean;
  /** The category was inferred from the counterparty and description. */
  autoCategorized: boolean;
};

export type DraftField = Exclude<keyof DraftFormValues, "category">;

/** The workspace currency and rates a draft is checked and converted against. */
export type DraftContext = {
  currency: string;
  fxRates?: Record<string, number>;
};

/** Entries and subscriptions fall back to different categories on the server. */
export type CategoryKind = "entry" | "subscription";

// The API's own fallbacks for a blank category: ledger/actions/entry_actions.py for entries,
// ledger/subscriptions/repository.py for subscriptions.
const FALLBACK_CATEGORIES: Record<CategoryKind, Record<"income" | "expense", string>> = {
  entry: { income: "income", expense: "other" },
  subscription: { income: "income", expense: "software" },
};

export function fallbackCategory(
  direction: DraftFormValues["direction"],
  kind: CategoryKind,
): string {
  return FALLBACK_CATEGORIES[kind][direction === "income" ? "income" : "expense"];
}

/** The ISO code a currency field stands for; blank means the workspace currency. */
export function formCurrency(raw: string, workspaceCurrency: string): string {
  return (raw.trim() || workspaceCurrency || "USD").toUpperCase();
}

/** Form values for a saved entry or an extracted draft; missing fields stay blank. */
export function draftFormValues(
  draft: Partial<Draft> | null | undefined,
  workspaceCurrency: string,
): DraftFormValues {
  return {
    direction: draft?.direction ?? "",
    status: draft?.status ?? "",
    amount: draft?.amount ?? "",
    currency: formCurrency(draft?.currency ?? "", workspaceCurrency),
    counterparty: draft?.counterparty ?? "",
    reference: draft?.reference ?? "",
    category: draft?.category ?? "",
    issuedOn: draft?.issued_on ?? "",
    paidOn: draft?.paid_on ?? "",
    description: draft?.description ?? "",
  };
}

// Until the user picks one, the category follows the counterparty and description, and
// falls back to the server's default for `kind` (or stays blank) when nothing matches.
function syncCategory(state: DraftFormState, kind?: CategoryKind): DraftFormState {
  if (state.categoryTouched) return state;
  const inferred = inferClientCategory(state.counterparty, state.description, state.direction);
  return {
    ...state,
    category: inferred ?? (kind ? fallbackCategory(state.direction, kind) : ""),
    autoCategorized: Boolean(inferred),
  };
}

export function initialDraftState(values: DraftFormValues, kind?: CategoryKind): DraftFormState {
  const categoryTouched = Boolean(values.category.trim());
  return syncCategory({ ...values, categoryTouched, autoCategorized: false }, kind);
}

/** Applies a user edit: a paid status gets a paid date, and the category follows the text. */
export function editDraft<K extends DraftField>(
  state: DraftFormState,
  field: K,
  value: DraftFormValues[K],
  kind?: CategoryKind,
): DraftFormState {
  const next: DraftFormState = { ...state, [field]: value };
  if (field === "currency") next.currency = next.currency.toUpperCase();
  if (field === "status" && next.status === "paid" && !next.paidOn.trim()) {
    next.paidOn = next.issuedOn.trim() || todayIso();
  }
  const followsText = field === "counterparty" || field === "description" || field === "direction";
  return followsText ? syncCategory(next, kind) : next;
}

/** A category the user chose; clearing it hands the choice back to inference. */
export function pickCategory(
  state: DraftFormState,
  category: string,
  userPicked = true,
): DraftFormState {
  if (!category.trim()) {
    return { ...state, category, categoryTouched: false, autoCategorized: false };
  }
  if (!userPicked) return { ...state, category };
  return { ...state, category, categoryTouched: true, autoCategorized: false };
}

/**
 * The amount the API will store: at most two decimals, rounded half-up to the currency's minor
 * unit like ledger/schemas.py stored_money. Null when it is not a number above zero.
 */
export function payloadAmount(raw: string, currency: string): string | null {
  const normalized = normalizeAmountInput(raw);
  const amount = normalized
    ? quantizeDecimal(normalized, Math.min(2, currencyMinorUnits(currency)))
    : null;
  return amount !== null && Number(amount) > 0 ? amount : null;
}

export function unsupportedCurrencyMessage(currency: string): string {
  return (
    `${currency} is not in the ${SUPPORTED_CURRENCY_COUNT} supported FX currencies. ` +
    "Choose a supported currency before saving."
  );
}

/** A requirement a form checks before it saves; "choices" means direction and status. */
export type DraftCheck =
  | "choices"
  | "amount"
  | "currency"
  | "counterparty"
  | "issuedOn"
  | "paidOn"
  | "description";

/** What the entry editors require, in the order their fields appear. */
export const ENTRY_CHECKS: readonly DraftCheck[] = [
  "choices",
  "amount",
  "currency",
  "counterparty",
  "issuedOn",
  "paidOn",
  "description",
];

const CHECK_PROMPTS: Record<Exclude<DraftCheck, "currency">, string> = {
  choices: "Choose both direction and payment status",
  amount: "Enter a valid amount greater than zero",
  counterparty: "Enter a counterparty name",
  issuedOn: "Choose an issued date",
  paidOn: "Choose a paid date",
  description: "Enter a description",
};

function passes(check: DraftCheck, values: DraftFormValues, context: DraftContext): boolean {
  const currency = formCurrency(values.currency, context.currency);
  switch (check) {
    case "choices":
      return Boolean(values.direction && values.status);
    case "amount":
      return payloadAmount(values.amount, currency) !== null;
    case "currency":
      return isSupportedCurrency(currency, context.fxRates);
    case "paidOn":
      return values.status !== "paid" || Boolean(values.paidOn.trim());
    default:
      return Boolean(values[check].trim());
  }
}

/**
 * The message for the first failed check, or null. `action` ends the sentence, as in
 * "Enter a description before saving to the ledger."
 */
export function draftProblem(
  values: DraftFormValues,
  checks: readonly DraftCheck[],
  action: string,
  context: DraftContext,
): string | null {
  const failed = checks.find((check) => !passes(check, values, context));
  if (!failed) return null;
  if (failed === "currency") {
    return unsupportedCurrencyMessage(formCurrency(values.currency, context.currency));
  }
  return `${CHECK_PROMPTS[failed]} before ${action}.`;
}

function clean(value: string): string | null {
  return value.trim() || null;
}

/** The API draft for the form's values; callers add evidence and recurrence. */
export function toDraftPayload(values: DraftFormValues, context: DraftContext): Draft {
  const currency = formCurrency(values.currency, context.currency);
  return {
    direction: values.direction || null,
    status: values.status || null,
    counterparty: clean(values.counterparty),
    reference: clean(values.reference),
    description: clean(values.description),
    category: clean(values.category),
    amount: payloadAmount(values.amount, currency),
    currency,
    issued_on: clean(values.issuedOn),
    paid_on: values.status === "paid" ? clean(values.paidOn) : null,
    evidence: null,
  };
}

/**
 * The draft that a bulk approval saves for a pending document without opening its form, or null
 * when the document needs a review first. A blank category takes the inferred one, then the API's
 * entry fallback, so the saved row matches the category the chat card shows for the same draft.
 */
export function buildApprovableDraft(
  doc: LedgerDocument,
  fallbackCurrency: string,
  inferredCategory?: string | null,
  fxRates?: Record<string, number>,
): Draft | null {
  const draft = doc.draft;
  if (!draft) return null;
  if (draft.direction !== "income" && draft.direction !== "expense") return null;
  if (draft.status !== "paid" && draft.status !== "open") return null;

  const currency = formCurrency(draft.currency ?? "", fallbackCurrency);
  if (!isSupportedCurrency(currency, fxRates)) return null;
  const amount = payloadAmount(draft.amount ?? "", currency);
  if (!amount) return null;

  const issuedOn = draft.issued_on?.trim() || draft.paid_on?.trim() || null;
  if (!issuedOn || !ISO_DATE_RE.test(issuedOn)) return null;

  const paidOn = draft.status === "paid" ? draft.paid_on?.trim() || issuedOn : null;
  if (draft.status === "paid" && (!paidOn || !ISO_DATE_RE.test(paidOn))) return null;

  const counterparty = draft.counterparty?.trim() || draft.description?.trim() || null;
  if (!counterparty) return null;

  return {
    direction: draft.direction,
    status: draft.status,
    counterparty,
    reference: draft.reference?.trim() || null,
    description: draft.description?.trim() || counterparty,
    category:
      draft.category?.trim() ||
      inferredCategory?.trim() ||
      fallbackCategory(draft.direction, "entry"),
    amount,
    currency,
    issued_on: issuedOn,
    paid_on: paidOn,
    evidence: draft.evidence ?? null,
    ...(draft.is_recurring
      ? {
          is_recurring: true,
          cadence_unit: draft.cadence_unit ?? "month",
          cadence_interval: draft.cadence_interval ?? 1,
          billing_day: draft.billing_day ?? null,
          billing_month: draft.billing_month ?? null,
        }
      : {}),
  };
}

/** "€42.50 EUR → $45.90 USD" while the amount is in another supported currency, else null. */
export function fxPreview(values: DraftFormValues, context: DraftContext): string | null {
  const from = formCurrency(values.currency, context.currency);
  const base = context.currency.trim().toUpperCase();
  if (!base || from === base || !isSupportedCurrency(from, context.fxRates)) return null;
  const normalized = normalizeAmountInput(values.amount);
  const numeric = normalized ? Number(normalized) : Number.NaN;
  if (!Number.isFinite(numeric) || numeric <= 0) return null;
  const converted = convertAmountClientStrict(numeric, from, base, context.fxRates);
  if (converted === null) return null;
  return `${formatFxAmount(numeric, from)} → ${formatFxAmount(converted, base)}`;
}

export type DraftFormOptions = DraftContext & {
  /** Fill a blank category with the server's fallback for this kind instead of leaving it blank. */
  categoryFallback?: CategoryKind;
  /** Receives the new state after each user edit. */
  onEdit?: (state: DraftFormState) => void;
};

/**
 * State for the transaction draft fields that DraftFields renders. `edit` and `pickCategory`
 * apply one user edit and clear the error; `update` writes values back from the server.
 */
export function useDraftForm(initial: DraftFormValues, options: DraftFormOptions) {
  const { categoryFallback, onEdit } = options;
  const [state, setState] = useState(() => initialDraftState(initial, categoryFallback));
  const [error, setError] = useState("");
  const currency = formCurrency(state.currency, options.currency);

  function commit(next: DraftFormState) {
    setState(next);
    setError("");
    onEdit?.(next);
  }

  const reset = useCallback(
    (values: DraftFormValues) => {
      setState(initialDraftState(values, categoryFallback));
      setError("");
    },
    [categoryFallback],
  );

  const update = useCallback((values: Partial<DraftFormValues>) => {
    setState((current) => ({ ...current, ...values }));
  }, []);

  return {
    values: state,
    currency,
    currencySupported: isSupportedCurrency(currency, options.fxRates),
    fxPreview: fxPreview(state, options),
    error,
    setError,
    edit<K extends DraftField>(field: K, value: DraftFormValues[K]) {
      commit(editDraft(state, field, value, categoryFallback));
    },
    pickCategory(category: string, meta?: { userPicked: boolean }) {
      commit(pickCategory(state, category, meta?.userPicked));
    },
    reset,
    update,
    /** Shows the first problem, if any, and says whether the values can be saved. */
    validate(checks: readonly DraftCheck[], action: string): boolean {
      const problem = draftProblem(state, checks, action, options);
      setError(problem ?? "");
      return problem === null;
    },
    toPayload: () => toDraftPayload(state, options),
  };
}

export type DraftForm = ReturnType<typeof useDraftForm>;

const PRESET_CADENCES = {
  monthly: { unit: "month", interval: 1 },
  quarterly: { unit: "month", interval: 3 },
  yearly: { unit: "year", interval: 1 },
  weekly: { unit: "week", interval: 1 },
  daily: { unit: "day", interval: 1 },
} as const satisfies Record<string, { unit: CadenceUnit; interval: number }>;

export type CadencePreset = keyof typeof PRESET_CADENCES | "custom";

/** The preset a form offers for this cadence, or "custom". */
export function presetForCadence(
  unit: CadenceUnit,
  interval: number,
  offered: readonly string[],
): CadencePreset {
  const presets = Object.keys(PRESET_CADENCES) as (keyof typeof PRESET_CADENCES)[];
  const match = presets.find(
    (preset) =>
      offered.includes(preset) &&
      PRESET_CADENCES[preset].unit === unit &&
      PRESET_CADENCES[preset].interval === interval,
  );
  return match ?? "custom";
}

export function cadenceForPreset(
  preset: CadencePreset,
): { unit: CadenceUnit; interval: number } | null {
  return preset === "custom" ? null : PRESET_CADENCES[preset];
}

function clampInt(raw: string, min: number, max: number): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const num = Number(trimmed);
  if (!Number.isFinite(num)) return null;
  return Math.max(min, Math.min(max, Math.round(num)));
}

export type Cadence = { interval: number; billingDay: number | null; billingMonth: number | null };

/** The typed cadence fields, keeping billing day and month only where the unit uses them. */
export function parseCadence(
  unit: CadenceUnit,
  interval: string,
  billingDay: string,
  billingMonth: string,
): Cadence {
  return {
    interval: clampInt(interval, 1, 366) ?? 1,
    billingDay: unit === "month" || unit === "year" ? clampInt(billingDay, 1, 31) : null,
    billingMonth: unit === "year" ? clampInt(billingMonth, 1, 12) : null,
  };
}

/** Day and month of a YYYY-MM-DD date, which a recurring plan bills on by default. */
export function billingAnchor(iso: string): { day: number; month: number } | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null;
  return { day: Number(iso.slice(8, 10)), month: Number(iso.slice(5, 7)) };
}

type RecurringDraft = Required<
  Pick<
    Draft,
    "is_recurring" | "cadence_unit" | "cadence_interval" | "billing_day" | "billing_month"
  >
>;

/** The draft's recurrence; a missing billing day or month comes from `anchorIso`, like the API. */
export function recurringDraft(
  recurring: boolean,
  unit: CadenceUnit,
  cadence: Cadence,
  anchorIso: string,
): RecurringDraft {
  if (!recurring) {
    return {
      is_recurring: false,
      cadence_unit: null,
      cadence_interval: null,
      billing_day: null,
      billing_month: null,
    };
  }
  const anchor = billingAnchor(anchorIso);
  const billsOnDay = unit === "month" || unit === "year";
  return {
    is_recurring: true,
    cadence_unit: unit,
    cadence_interval: cadence.interval,
    billing_day: billsOnDay ? (cadence.billingDay ?? anchor?.day ?? null) : null,
    billing_month: unit === "year" ? (cadence.billingMonth ?? anchor?.month ?? null) : null,
  };
}

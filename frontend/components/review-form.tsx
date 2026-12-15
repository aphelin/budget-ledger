"use client";

import { useEffect, useId, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";

import {
  formatFxAmount,
  inferClientCategory,
  type CategoryMainItem,
} from "@/lib/categories";
import { CategoryPicker } from "./category-picker";
import { DatePicker } from "./date-picker";
import {
  CURRENCY_SELECT_OPTIONS,
  SUPPORTED_CURRENCY_COUNT,
  convertAmountClientStrict,
  isSupportedCurrency,
} from "./fx-converter";
import { GlassSelect, type GlassSelectOption } from "./glass-select";
import {
  CALENDAR_MONTH_NAMES,
  fileKindBadge,
  formatScheduleSummaryClient,
  normalizeAmountInput,
  originalUrl,
  todayIso,
  type CadenceUnit,
  type Draft,
  type LedgerDocument,
} from "@/lib/ledger";
import { SubscriptionNavIcon } from "./nav-icons";

type ReviewCadencePreset = "monthly" | "quarterly" | "yearly" | "weekly" | "custom";

const REVIEW_CADENCE_PRESETS: GlassSelectOption[] = [
  { value: "monthly", label: "Monthly", hint: "Every month" },
  { value: "quarterly", label: "Every 3 months", hint: "Quarterly" },
  { value: "yearly", label: "Yearly", hint: "Once a year" },
  { value: "weekly", label: "Weekly", hint: "Every 7 days" },
  { value: "custom", label: "Custom", hint: "Custom interval" },
];

const REVIEW_CADENCE_UNITS: GlassSelectOption[] = [
  { value: "month", label: "Months" },
  { value: "year", label: "Years" },
  { value: "week", label: "Weeks" },
  { value: "day", label: "Days" },
];

const REVIEW_BILLING_MONTHS: GlassSelectOption[] = CALENDAR_MONTH_NAMES.map((name, idx) => ({
  value: String(idx + 1),
  label: name,
}));

function deriveReviewPreset(unit: CadenceUnit, interval: number): ReviewCadencePreset {
  if (unit === "month" && interval === 1) return "monthly";
  if (unit === "month" && interval === 3) return "quarterly";
  if (unit === "year" && interval === 1) return "yearly";
  if (unit === "week" && interval === 1) return "weekly";
  return "custom";
}

function clampReviewInt(raw: string, min: number, max: number): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const num = Number(trimmed);
  if (!Number.isFinite(num)) return null;
  return Math.max(min, Math.min(max, Math.round(num)));
}

const DIRECTION_OPTIONS: GlassSelectOption[] = [
  { value: "expense", label: "Expense", dotColor: "var(--dot-rose, #be123c)", hint: "Money going out" },
  { value: "income", label: "Income", dotColor: "var(--dot-moss, #4d7c0f)", hint: "Money coming in" },
];

const STATUS_OPTIONS: GlassSelectOption[] = [
  { value: "paid", label: "Paid", dotColor: "var(--dot-moss, #4d7c0f)", hint: "Settled in cash flow" },
  { value: "open", label: "Open", dotColor: "var(--dot-ochre, #b45309)", hint: "Unpaid or pending" },
];

function renderHighlightedSource(text: string, evidence: string | null): ReactNode {
  if (!evidence) return text;
  const trimmed = evidence.trim();
  if (!trimmed) return text;
  const idx = text.toLowerCase().indexOf(trimmed.toLowerCase());
  if (idx === -1) return text;
  const before = text.slice(0, idx);
  const match = text.slice(idx, idx + trimmed.length);
  const after = text.slice(idx + trimmed.length);
  return (
    <>
      {before}
      <mark className="evidence-mark">{match}</mark>
      {after}
    </>
  );
}

export type ReviewFormProps = {
  document: LedgerDocument;
  currency: string;
  fxRates?: Record<string, number>;
  taxonomy?: readonly CategoryMainItem[];
  busy: boolean;
  onOpenSettings?: () => void;
  onReview: (decision: "approve" | "reject", draft: Draft | null) => void;
};

export function ReviewForm({
  document,
  currency,
  fxRates,
  taxonomy,
  busy,
  onOpenSettings,
  onReview,
}: ReviewFormProps) {
  const draft = document.draft;
  const inferredInitial = !draft?.category
    ? inferClientCategory(
        draft?.counterparty ?? "",
        draft?.description ?? "",
        draft?.direction ?? "",
      )
    : null;

  const directionId = useId();
  const statusId = useId();
  const currencyId = useId();
  const issuedDateId = useId();
  const paidDateId = useId();
  const recurringToggleId = useId();
  const cadencePresetId = useId();
  const cadenceUnitId = useId();
  const billingMonthId = useId();

  const initialAnchorDate = draft?.paid_on ?? draft?.issued_on ?? todayIso();
  const initialUnit: CadenceUnit = draft?.cadence_unit ?? "month";
  const initialInterval = draft?.cadence_interval ?? 1;
  const initialDay =
    draft?.billing_day ??
    (/^\d{4}-\d{2}-\d{2}$/.test(initialAnchorDate) ? Number(initialAnchorDate.slice(8, 10)) : 1);
  const initialMonth =
    draft?.billing_month ??
    (/^\d{4}-\d{2}-\d{2}$/.test(initialAnchorDate) ? Number(initialAnchorDate.slice(5, 7)) : 1);

  const [direction, setDirection] = useState<"" | "income" | "expense">(draft?.direction ?? "");
  const [status, setStatus] = useState<"" | "paid" | "open">(draft?.status ?? "");
  const [validationError, setValidationError] = useState("");
  const [amount, setAmount] = useState(draft?.amount ?? "");
  const [curr, setCurr] = useState((draft?.currency?.trim() || currency || "USD").toUpperCase());
  const [counterparty, setCounterparty] = useState(draft?.counterparty ?? "");
  const [reference, setReference] = useState(draft?.reference ?? "");
  const [category, setCategory] = useState(draft?.category ?? inferredInitial ?? "");
  const [categoryTouched, setCategoryTouched] = useState(Boolean(draft?.category));
  const [autoCategorized, setAutoCategorized] = useState(
    !draft?.category && Boolean(inferredInitial),
  );
  const [issuedOn, setIssuedOn] = useState(draft?.issued_on ?? "");
  const [paidOn, setPaidOn] = useState(draft?.paid_on ?? "");
  const [description, setDescription] = useState(draft?.description ?? "");

  const [isRecurring, setIsRecurring] = useState(Boolean(draft?.is_recurring));
  const [detectedRecurring, setDetectedRecurring] = useState(Boolean(draft?.is_recurring));
  const [cadencePreset, setCadencePreset] = useState<ReviewCadencePreset>(
    deriveReviewPreset(initialUnit, initialInterval),
  );
  const [cadenceUnit, setCadenceUnit] = useState<CadenceUnit>(initialUnit);
  const [cadenceInterval, setCadenceInterval] = useState(String(initialInterval));
  const [billingDay, setBillingDay] = useState(String(initialDay));
  const [billingMonth, setBillingMonth] = useState(String(initialMonth));

  const prevDocIdRef = useRef(document.id);
  useEffect(() => {
    if (prevDocIdRef.current === document.id) return;
    prevDocIdRef.current = document.id;

    const nextDraft = document.draft;
    const nextInferred = !nextDraft?.category
      ? inferClientCategory(
          nextDraft?.counterparty ?? "",
          nextDraft?.description ?? "",
          nextDraft?.direction ?? "",
        )
      : null;

    const anchor = nextDraft?.paid_on ?? nextDraft?.issued_on ?? todayIso();
    const nextUnit: CadenceUnit = nextDraft?.cadence_unit ?? "month";
    const nextInterval = nextDraft?.cadence_interval ?? 1;
    const nextDay =
      nextDraft?.billing_day ??
      (/^\d{4}-\d{2}-\d{2}$/.test(anchor) ? Number(anchor.slice(8, 10)) : 1);
    const nextMonth =
      nextDraft?.billing_month ??
      (/^\d{4}-\d{2}-\d{2}$/.test(anchor) ? Number(anchor.slice(5, 7)) : 1);

    setDirection(nextDraft?.direction ?? "");
    setStatus(nextDraft?.status ?? "");
    setValidationError("");
    setAmount(nextDraft?.amount ?? "");
    setCurr((nextDraft?.currency?.trim() || currency || "USD").toUpperCase());
    setCounterparty(nextDraft?.counterparty ?? "");
    setReference(nextDraft?.reference ?? "");
    setCategory(nextDraft?.category ?? nextInferred ?? "");
    setCategoryTouched(Boolean(nextDraft?.category));
    setAutoCategorized(!nextDraft?.category && Boolean(nextInferred));
    setIssuedOn(nextDraft?.issued_on ?? "");
    setPaidOn(nextDraft?.paid_on ?? "");
    setDescription(nextDraft?.description ?? "");
    setIsRecurring(Boolean(nextDraft?.is_recurring));
    setDetectedRecurring(Boolean(nextDraft?.is_recurring));
    setCadencePreset(deriveReviewPreset(nextUnit, nextInterval));
    setCadenceUnit(nextUnit);
    setCadenceInterval(String(nextInterval));
    setBillingDay(String(nextDay));
    setBillingMonth(String(nextMonth));
  }, [document, currency]);

  function syncAutoCategory(
    nextCounterparty: string,
    nextDescription: string,
    nextDirection: "" | "income" | "expense",
  ) {
    if (categoryTouched) return;
    const inferred = inferClientCategory(nextCounterparty, nextDescription, nextDirection);
    if (inferred) {
      setCategory(inferred);
      setAutoCategorized(true);
    } else if (autoCategorized) {
      setCategory("");
      setAutoCategorized(false);
    }
  }

  function clean(val: string) {
    const trimmed = val.trim();
    return trimmed || null;
  }

  const normalizedCurr = (curr.trim() || currency || "USD").toUpperCase();
  const currencySupported = isSupportedCurrency(normalizedCurr, fxRates);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!direction || !status) {
      setValidationError("Choose both direction and payment status before saving to the ledger.");
      return;
    }
    const normalizedAmount = normalizeAmountInput(amount);
    const numericAmount = normalizedAmount ? Number(normalizedAmount) : Number.NaN;
    if (!normalizedAmount || !Number.isFinite(numericAmount) || numericAmount <= 0) {
      setValidationError("Enter a valid amount greater than zero before saving to the ledger.");
      return;
    }
    if (!currencySupported) {
      setValidationError(
        `${normalizedCurr} is not in the ${SUPPORTED_CURRENCY_COUNT} supported FX currencies. Choose a supported currency before saving.`,
      );
      return;
    }
    if (!clean(counterparty)) {
      setValidationError("Enter a counterparty name before saving to the ledger.");
      return;
    }
    if (!clean(issuedOn)) {
      setValidationError("Choose an issued date before saving to the ledger.");
      return;
    }
    if (status === "paid" && !clean(paidOn)) {
      setValidationError("Choose a paid date before saving to the ledger.");
      return;
    }
    if (!clean(description)) {
      setValidationError("Enter a description before saving to the ledger.");
      return;
    }
    setValidationError("");

    const resolvedInterval = clampReviewInt(cadenceInterval, 1, 366) ?? 1;
    const anchorIso = (status === "paid" ? clean(paidOn) : null) ?? clean(issuedOn) ?? todayIso();
    const fallbackDay = /^\d{4}-\d{2}-\d{2}$/.test(anchorIso) ? Number(anchorIso.slice(8, 10)) : 1;
    const fallbackMonth = /^\d{4}-\d{2}-\d{2}$/.test(anchorIso) ? Number(anchorIso.slice(5, 7)) : 1;
    const resolvedBillingDay =
      cadenceUnit === "month" || cadenceUnit === "year"
        ? clampReviewInt(billingDay, 1, 31) ?? fallbackDay
        : null;
    const resolvedBillingMonth =
      cadenceUnit === "year" ? clampReviewInt(billingMonth, 1, 12) ?? fallbackMonth : null;

    onReview("approve", {
      direction: (clean(direction) as Draft["direction"]) ?? null,
      status: (clean(status) as Draft["status"]) ?? null,
      counterparty: clean(counterparty),
      reference: clean(reference),
      description: clean(description),
      category: clean(category),
      amount: normalizedAmount,
      currency: clean(curr)?.toUpperCase() ?? null,
      issued_on: clean(issuedOn),
      paid_on: status === "paid" ? clean(paidOn) : null,
      evidence: draft?.evidence ?? null,
      is_recurring: isRecurring,
      cadence_unit: isRecurring ? cadenceUnit : null,
      cadence_interval: isRecurring ? resolvedInterval : null,
      billing_day: isRecurring ? resolvedBillingDay : null,
      billing_month: isRecurring ? resolvedBillingMonth : null,
    });
  }

  const currencyOptions = useMemo<GlassSelectOption[]>(() => {
    const code = normalizedCurr;
    if (!code || CURRENCY_SELECT_OPTIONS.some((opt) => opt.value === code)) {
      return CURRENCY_SELECT_OPTIONS;
    }
    return [{ value: code, label: `${code} (unsupported)` }, ...CURRENCY_SELECT_OPTIONS];
  }, [normalizedCurr]);

  const fxPreview = useMemo(() => {
    const from = normalizedCurr;
    const base = currency.trim().toUpperCase();
    if (!from || !base || from === base || !currencySupported) return null;
    const normalized = normalizeAmountInput(amount);
    const numeric = normalized ? Number(normalized) : Number.NaN;
    if (!Number.isFinite(numeric) || numeric <= 0) return null;
    const converted = convertAmountClientStrict(numeric, from, base, fxRates);
    if (converted === null) return null;
    return `${formatFxAmount(numeric, from)} → ${formatFxAmount(converted, base)}`;
  }, [amount, normalizedCurr, currency, currencySupported, fxRates]);

  const categoryInputId = "category-input-" + document.id;

  const evidenceDiffers =
    Boolean(draft?.evidence) &&
    Boolean(document.source) &&
    draft!.evidence!.trim() !== document.source!.text.trim();

  return (
    <form className="review-layout" onSubmit={submit} aria-label={"Review " + document.filename}>
      <div className="source-panel">
        <div className="source-meta-row">
          <span className="kind-badge">{fileKindBadge(document.filename)}</span>
          {document.source && <span className="qa-default-month">{document.source.label}</span>}
        </div>
        {evidenceDiffers && (
          <div className="evidence-callout">
            <span className="evidence-label">Extracted evidence</span>
            <p>{draft?.evidence}</p>
          </div>
        )}
        {document.source ? (
          <blockquote className="source-excerpt">
            {renderHighlightedSource(document.source.text, draft?.evidence ?? null)}
          </blockquote>
        ) : (
          <p className="qa-default-month">No text excerpt stored for this file.</p>
        )}
        <div className="source-actions">
          <a href={originalUrl(document.id)} target="_blank" rel="noreferrer">View original document</a>
          <a href={originalUrl(document.id, true)} download={document.filename}>Download file</a>
        </div>
      </div>

      <fieldset className="review-fields" disabled={busy}>
        {validationError && (
          <p className="msg-error full-field" role="alert">
            {validationError}
          </p>
        )}
        <div className="glass-field">
          <label htmlFor={directionId}>Direction</label>
          <GlassSelect
            id={directionId}
            name="direction"
            ariaLabel="Direction"
            value={direction}
            options={DIRECTION_OPTIONS}
            placeholder="Choose direction"
            disabled={busy}
            required
            onChange={(next) => {
              const typed = next as typeof direction;
              setDirection(typed);
              setValidationError("");
              syncAutoCategory(counterparty, description, typed);
            }}
          />
        </div>
        <div className="glass-field">
          <label htmlFor={statusId}>Payment status</label>
          <GlassSelect
            id={statusId}
            name="status"
            ariaLabel="Payment status"
            value={status}
            options={STATUS_OPTIONS}
            placeholder="Choose status"
            disabled={busy}
            required
            onChange={(next) => {
              const typed = next as typeof status;
              setStatus(typed);
              if (typed === "paid" && !paidOn.trim()) {
                setPaidOn(issuedOn.trim() || todayIso());
              }
              setValidationError("");
            }}
          />
        </div>
        <label>
          Amount
          <input
            name="amount"
            inputMode="decimal"
            value={amount}
            onChange={(event) => {
              setAmount(event.target.value);
              setValidationError("");
            }}
            required
          />
        </label>
        <div className="glass-field">
          <label htmlFor={currencyId}>Currency</label>
          <GlassSelect
            id={currencyId}
            name="currency"
            ariaLabel="Currency"
            value={normalizedCurr}
            options={currencyOptions}
            disabled={busy}
            required
            onChange={(next) => {
              setCurr(next.toUpperCase());
              setValidationError("");
            }}
          />
        </div>
        {!currencySupported && (
          <p className="msg-error full-field" role="alert">
            {normalizedCurr} is not in the {SUPPORTED_CURRENCY_COUNT} supported FX currencies. Choose a supported currency before saving.
          </p>
        )}
        {fxPreview && (
          <div className="fx-preview-pill full-field" role="status" aria-live="polite">
            <span className="fx-preview-dot" aria-hidden="true" />
            <span className="fx-preview-label">Base conversion</span>
            <span className="fx-preview-value">{fxPreview}</span>
          </div>
        )}
        <label>
          Counterparty
          <input
            name="counterparty"
            value={counterparty}
            onChange={(event) => {
              const next = event.target.value;
              setCounterparty(next);
              setValidationError("");
              syncAutoCategory(next, description, direction);
            }}
            maxLength={160}
            required
          />
        </label>
        <label>
          Reference
          <input
            name="reference"
            value={reference}
            onChange={(event) => setReference(event.target.value)}
            maxLength={160}
          />
        </label>
        <div className={"glass-field" + (status !== "paid" ? " full-field" : "")}>
          <label htmlFor={issuedDateId}>Issued date</label>
          <DatePicker
            id={issuedDateId}
            name="issued_on"
            ariaLabel="Issued date"
            value={issuedOn}
            disabled={busy}
            required
            onChange={(next) => {
              setIssuedOn(next);
              setValidationError("");
            }}
          />
        </div>
        {status === "paid" && (
          <div className="paid-date-field">
            <div className="glass-field">
              <label htmlFor={paidDateId}>Paid date</label>
              <DatePicker
                id={paidDateId}
                name="paid_on"
                ariaLabel="Paid date"
                value={paidOn}
                disabled={busy}
                required
                quickAction={
                  issuedOn && paidOn !== issuedOn
                    ? { label: "Use issued date", value: issuedOn }
                    : null
                }
                onChange={(next) => {
                  setPaidOn(next);
                  setValidationError("");
                }}
              />
            </div>
          </div>
        )}
        <div className="category-field-block full-field">
          <div className="field-label-row">
            <label htmlFor={categoryInputId}>Category</label>
          </div>
          <CategoryPicker
            id={categoryInputId}
            name="category"
            ariaLabel="Category"
            value={category}
            direction={direction}
            taxonomy={taxonomy}
            disabled={busy}
            required
            autoCategorized={Boolean(autoCategorized && category)}
            onOpenSettings={onOpenSettings}
            onChange={(next, meta) => {
              setCategory(next);
              if (next.trim() === "") {
                setCategoryTouched(false);
                setAutoCategorized(false);
              } else if (meta?.userPicked !== false) {
                setCategoryTouched(true);
                setAutoCategorized(false);
              }
            }}
          />
        </div>
        <label className="full-field">
          Description
          <input
            name="description"
            value={description}
            onChange={(event) => {
              const next = event.target.value;
              setDescription(next);
              setValidationError("");
              syncAutoCategory(counterparty, next, direction);
            }}
            maxLength={1000}
            required
          />
        </label>

        <div className={"review-recurring-box full-field" + (isRecurring ? " is-enabled" : "")}>
          <div className="review-recurring-head">
            <label className="review-recurring-toggle" htmlFor={recurringToggleId}>
              <input
                id={recurringToggleId}
                type="checkbox"
                checked={isRecurring}
                disabled={busy}
                onChange={(event) => {
                  const checked = event.target.checked;
                  setIsRecurring(checked);
                  if (checked) {
                    const anchor = (status === "paid" ? paidOn : "") || issuedOn || todayIso();
                    if (/^\d{4}-\d{2}-\d{2}$/.test(anchor)) {
                      setBillingDay(String(Number(anchor.slice(8, 10))));
                      setBillingMonth(String(Number(anchor.slice(5, 7))));
                    }
                  }
                }}
              />
              <span className="review-recurring-title">
                <SubscriptionNavIcon size={15} />
                <span>Save as recurring subscription</span>
              </span>
            </label>
            {detectedRecurring && (
              <span className="review-recurring-detected">Detected from document</span>
            )}
          </div>

          {isRecurring && (
            <div className="review-recurring-grid">
              <div className="glass-field">
                <label htmlFor={cadencePresetId}>Billing cadence</label>
                <GlassSelect
                  id={cadencePresetId}
                  compact
                  ariaLabel="Recurring cadence"
                  value={cadencePreset}
                  options={REVIEW_CADENCE_PRESETS}
                  disabled={busy}
                  onChange={(next) => {
                    const typed = next as ReviewCadencePreset;
                    setCadencePreset(typed);
                    if (typed === "monthly") {
                      setCadenceUnit("month");
                      setCadenceInterval("1");
                    } else if (typed === "quarterly") {
                      setCadenceUnit("month");
                      setCadenceInterval("3");
                    } else if (typed === "yearly") {
                      setCadenceUnit("year");
                      setCadenceInterval("1");
                    } else if (typed === "weekly") {
                      setCadenceUnit("week");
                      setCadenceInterval("1");
                    }
                  }}
                />
              </div>

              {cadencePreset === "custom" && (
                <>
                  <label>
                    Interval
                    <input
                      name="cadence_interval"
                      type="number"
                      min={1}
                      max={366}
                      inputMode="numeric"
                      value={cadenceInterval}
                      onChange={(event) => setCadenceInterval(event.target.value)}
                    />
                  </label>
                  <div className="glass-field">
                    <label htmlFor={cadenceUnitId}>Unit</label>
                    <GlassSelect
                      id={cadenceUnitId}
                      compact
                      ariaLabel="Recurring cadence unit"
                      value={cadenceUnit}
                      options={REVIEW_CADENCE_UNITS}
                      disabled={busy}
                      onChange={(next) => setCadenceUnit(next as CadenceUnit)}
                    />
                  </div>
                </>
              )}

              {cadenceUnit === "year" && (
                <div className="glass-field">
                  <label htmlFor={billingMonthId}>Billing month</label>
                  <GlassSelect
                    id={billingMonthId}
                    compact
                    ariaLabel="Recurring billing month"
                    value={billingMonth}
                    options={REVIEW_BILLING_MONTHS}
                    disabled={busy}
                    onChange={setBillingMonth}
                  />
                </div>
              )}

              {(cadenceUnit === "month" || cadenceUnit === "year") && (
                <label>
                  Billing day (1–31)
                  <input
                    name="billing_day"
                    type="number"
                    min={1}
                    max={31}
                    inputMode="numeric"
                    value={billingDay}
                    onChange={(event) => setBillingDay(event.target.value)}
                  />
                </label>
              )}

              <p className="review-recurring-preview">
                Creates recurring plan:{" "}
                <strong>
                  {formatScheduleSummaryClient(
                    cadenceUnit,
                    clampReviewInt(cadenceInterval, 1, 366) ?? 1,
                    cadenceUnit === "month" || cadenceUnit === "year"
                      ? clampReviewInt(billingDay, 1, 31)
                      : null,
                    cadenceUnit === "year" ? clampReviewInt(billingMonth, 1, 12) : null,
                  )}
                </strong>
              </p>
            </div>
          )}
        </div>

        <div className="full-field review-actions">
          <button className="btn btn-dark" type="submit" disabled={busy || !currencySupported}>
            {busy ? "Saving…" : "Save to ledger"}
          </button>
          <button
            className="btn btn-secondary"
            type="button"
            disabled={busy}
            onClick={() => {
              if (!busy) onReview("reject", null);
            }}
          >
            Reject draft
          </button>
        </div>
      </fieldset>
    </form>
  );
}

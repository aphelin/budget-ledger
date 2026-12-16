"use client";

import { useId, useState, type FormEvent, type ReactNode } from "react";

import type { CategoryMainItem } from "@/lib/categories";
import {
  ENTRY_CHECKS,
  billingAnchor,
  cadenceForPreset,
  draftFormValues,
  parseCadence,
  presetForCadence,
  recurringDraft,
  useDraftForm,
  type CadencePreset,
} from "@/lib/draft-form";
import { DraftFields } from "./draft-fields";
import { GlassSelect, type GlassSelectOption } from "./glass-select";
import {
  CALENDAR_MONTH_NAMES,
  fileKindBadge,
  formatScheduleSummaryClient,
  originalUrl,
  todayIso,
  type CadenceUnit,
  type Draft,
  type LedgerDocument,
} from "@/lib/ledger";
import { SubscriptionNavIcon } from "./nav-icons";

const REVIEW_CADENCE_PRESETS: GlassSelectOption[] = [
  { value: "monthly", label: "Monthly", hint: "Every month" },
  { value: "quarterly", label: "Every 3 months", hint: "Quarterly" },
  { value: "yearly", label: "Yearly", hint: "Once a year" },
  { value: "weekly", label: "Weekly", hint: "Every 7 days" },
  { value: "custom", label: "Custom", hint: "Custom interval" },
];

const OFFERED_PRESETS = REVIEW_CADENCE_PRESETS.map((option) => option.value);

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

export function ReviewForm(props: ReviewFormProps) {
  // Keyed by document, so edits to one draft never carry over to the next.
  return <DocumentReview key={props.document.id} {...props} />;
}

function DocumentReview({
  document,
  currency,
  fxRates,
  taxonomy,
  busy,
  onOpenSettings,
  onReview,
}: ReviewFormProps) {
  const draft = document.draft;
  const form = useDraftForm(draftFormValues(draft, currency), { currency, fxRates });

  const recurringToggleId = useId();
  const cadencePresetId = useId();
  const cadenceUnitId = useId();
  const billingMonthId = useId();

  const initialUnit: CadenceUnit = draft?.cadence_unit ?? "month";
  const initialInterval = draft?.cadence_interval ?? 1;
  const initialAnchor = billingAnchor(draft?.paid_on ?? draft?.issued_on ?? todayIso());
  const detectedRecurring = Boolean(draft?.is_recurring);

  const [isRecurring, setIsRecurring] = useState(detectedRecurring);
  const [cadencePreset, setCadencePreset] = useState(() =>
    presetForCadence(initialUnit, initialInterval, OFFERED_PRESETS),
  );
  const [cadenceUnit, setCadenceUnit] = useState<CadenceUnit>(initialUnit);
  const [cadenceInterval, setCadenceInterval] = useState(String(initialInterval));
  const [billingDay, setBillingDay] = useState(
    String(draft?.billing_day ?? initialAnchor?.day ?? 1),
  );
  const [billingMonth, setBillingMonth] = useState(
    String(draft?.billing_month ?? initialAnchor?.month ?? 1),
  );
  const cadence = parseCadence(cadenceUnit, cadenceInterval, billingDay, billingMonth);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !form.validate(ENTRY_CHECKS, "saving to the ledger")) return;
    const payload = form.toPayload();
    onReview("approve", {
      ...payload,
      evidence: draft?.evidence ?? null,
      ...recurringDraft(
        isRecurring,
        cadenceUnit,
        cadence,
        payload.paid_on ?? payload.issued_on ?? todayIso(),
      ),
    });
  }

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
        {form.error && (
          <p className="msg-error full-field" role="alert">
            {form.error}
          </p>
        )}
        <DraftFields
          form={form}
          fields={[
            "direction",
            "status",
            "amount",
            "currency",
            "counterparty",
            "reference",
            "dates",
            "category",
            "description",
          ]}
          disabled={busy}
          taxonomy={taxonomy}
          onOpenSettings={onOpenSettings}
          fieldOptions={{
            direction: { placeholder: "Choose direction" },
            status: { placeholder: "Choose status" },
            category: { id: "category-input-" + document.id },
          }}
        />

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
                  if (!checked) return;
                  const { status, paidOn, issuedOn } = form.values;
                  const anchor = billingAnchor(
                    (status === "paid" ? paidOn : "") || issuedOn || todayIso(),
                  );
                  if (anchor) {
                    setBillingDay(String(anchor.day));
                    setBillingMonth(String(anchor.month));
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
                    const preset = next as CadencePreset;
                    setCadencePreset(preset);
                    const presetCadence = cadenceForPreset(preset);
                    if (presetCadence) {
                      setCadenceUnit(presetCadence.unit);
                      setCadenceInterval(String(presetCadence.interval));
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
                    cadence.interval,
                    cadence.billingDay,
                    cadence.billingMonth,
                  )}
                </strong>
              </p>
            </div>
          )}
        </div>

        <div className="full-field review-actions">
          <button className="btn btn-dark" type="submit" disabled={busy || !form.currencySupported}>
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

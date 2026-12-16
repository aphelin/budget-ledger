"use client";

import { Fragment, useId, useMemo, type ReactNode } from "react";

import type { CategoryMainItem } from "@/lib/categories";
import { unsupportedCurrencyMessage, type DraftForm, type DraftFormValues } from "@/lib/draft-form";
import { CategoryPicker } from "./category-picker";
import { DatePicker } from "./date-picker";
import { CURRENCY_SELECT_OPTIONS } from "./fx-converter";
import { GlassSelect, type GlassSelectOption } from "./glass-select";

export type DraftFieldName =
  | "direction"
  | "status"
  | "amount"
  | "currency"
  | "counterparty"
  | "reference"
  | "dates"
  | "category"
  | "description";

export type DraftFieldOptions = {
  id?: string;
  label?: string;
  placeholder?: string;
  /** Spans the full row (counterparty). */
  wide?: boolean;
  /** Not required (description). */
  optional?: boolean;
  /** Options for direction or status. */
  choices?: GlassSelectOption[];
};

const DIRECTION_OPTIONS: GlassSelectOption[] = [
  {
    value: "expense",
    label: "Expense",
    dotColor: "var(--dot-rose, #be123c)",
    hint: "Money going out",
  },
  {
    value: "income",
    label: "Income",
    dotColor: "var(--dot-moss, #4d7c0f)",
    hint: "Money coming in",
  },
];

const STATUS_OPTIONS: GlassSelectOption[] = [
  {
    value: "paid",
    label: "Paid",
    dotColor: "var(--dot-moss, #4d7c0f)",
    hint: "Settled in cash flow",
  },
  {
    value: "open",
    label: "Open",
    dotColor: "var(--dot-ochre, #b45309)",
    hint: "Unpaid or pending",
  },
];

export type DraftFieldsProps = {
  form: DraftForm;
  /** The fields to render, in order. */
  fields: readonly DraftFieldName[];
  /** The chat card's compact grid, which has no reference or date fields. */
  compact?: boolean;
  disabled?: boolean;
  taxonomy?: readonly CategoryMainItem[];
  onOpenSettings?: () => void;
  fieldOptions?: Partial<Record<DraftFieldName, DraftFieldOptions>>;
};

/** The transaction draft fields of the review form, entry drawers, chat card and plan drawer. */
export function DraftFields({
  form,
  fields,
  compact = false,
  disabled = false,
  taxonomy,
  onOpenSettings,
  fieldOptions = {},
}: DraftFieldsProps) {
  const baseId = useId();
  const { values } = form;

  const currencyOptions = useMemo<GlassSelectOption[]>(() => {
    const code = form.currency;
    if (!code || CURRENCY_SELECT_OPTIONS.some((opt) => opt.value === code)) {
      return CURRENCY_SELECT_OPTIONS;
    }
    return [{ value: code, label: `${code} (unsupported)` }, ...CURRENCY_SELECT_OPTIONS];
  }, [form.currency]);

  const unsupportedNote = (className: string) =>
    !form.currencySupported && (
      <p className={className} role="alert">
        {unsupportedCurrencyMessage(form.currency)}
      </p>
    );

  function renderField(field: DraftFieldName): ReactNode {
    const opts = fieldOptions[field] ?? {};
    const id = opts.id ?? baseId + field;
    switch (field) {
      case "direction":
        return (
          <div className="glass-field">
            <label htmlFor={id}>{opts.label ?? "Direction"}</label>
            <GlassSelect
              id={id}
              name="direction"
              ariaLabel="Direction"
              value={values.direction}
              options={opts.choices ?? DIRECTION_OPTIONS}
              placeholder={opts.placeholder}
              disabled={disabled}
              required
              onChange={(next) => form.edit("direction", next as DraftFormValues["direction"])}
            />
          </div>
        );
      case "status":
        return (
          <div className="glass-field">
            <label htmlFor={id}>{opts.label ?? "Payment status"}</label>
            <GlassSelect
              id={id}
              name="status"
              ariaLabel="Payment status"
              value={values.status}
              options={opts.choices ?? STATUS_OPTIONS}
              placeholder={opts.placeholder}
              disabled={disabled}
              required
              onChange={(next) => form.edit("status", next as DraftFormValues["status"])}
            />
          </div>
        );
      case "amount":
        return (
          <label>
            {opts.label ?? "Amount"}
            <input
              name="amount"
              inputMode="decimal"
              placeholder={opts.placeholder}
              value={values.amount}
              onChange={(event) => form.edit("amount", event.target.value)}
              required
            />
          </label>
        );
      case "currency":
        return (
          <>
            <div className="glass-field">
              <label htmlFor={id}>{opts.label ?? "Currency"}</label>
              <GlassSelect
                id={id}
                name="currency"
                ariaLabel="Currency"
                value={form.currency}
                options={currencyOptions}
                disabled={disabled}
                required
                onChange={(next) => form.edit("currency", next)}
              />
            </div>
            {unsupportedNote("msg-error full-field")}
            {form.fxPreview && (
              <div className="fx-preview-pill full-field" role="status" aria-live="polite">
                <span className="fx-preview-dot" aria-hidden="true" />
                <span className="fx-preview-label">Base conversion</span>
                <span className="fx-preview-value">{form.fxPreview}</span>
              </div>
            )}
          </>
        );
      case "counterparty":
        return (
          <label className={opts.wide ? "full-field" : undefined}>
            {opts.label ?? "Counterparty"}
            <input
              name="counterparty"
              placeholder={opts.placeholder}
              value={values.counterparty}
              onChange={(event) => form.edit("counterparty", event.target.value)}
              maxLength={160}
              required
            />
          </label>
        );
      case "reference":
        return (
          <label>
            {opts.label ?? "Reference"}
            <input
              name="reference"
              placeholder={opts.placeholder}
              value={values.reference}
              onChange={(event) => form.edit("reference", event.target.value)}
              maxLength={160}
            />
          </label>
        );
      case "dates":
        return (
          <>
            <div className={"glass-field" + (values.status !== "paid" ? " full-field" : "")}>
              <label htmlFor={id + "-issued"}>Issued date</label>
              <DatePicker
                id={id + "-issued"}
                name="issued_on"
                ariaLabel="Issued date"
                value={values.issuedOn}
                disabled={disabled}
                required
                onChange={(next) => form.edit("issuedOn", next)}
              />
            </div>
            {values.status === "paid" && (
              <div className="paid-date-field">
                <div className="glass-field">
                  <label htmlFor={id + "-paid"}>Paid date</label>
                  <DatePicker
                    id={id + "-paid"}
                    name="paid_on"
                    ariaLabel="Paid date"
                    value={values.paidOn}
                    disabled={disabled}
                    required
                    quickAction={
                      values.issuedOn && values.paidOn !== values.issuedOn
                        ? { label: "Use issued date", value: values.issuedOn }
                        : null
                    }
                    onChange={(next) => form.edit("paidOn", next)}
                  />
                </div>
              </div>
            )}
          </>
        );
      case "category":
        return (
          <div className="category-field-block full-field">
            <div className="field-label-row">
              <label htmlFor={id}>{opts.label ?? "Category"}</label>
            </div>
            <CategoryPicker
              id={id}
              name="category"
              ariaLabel="Category"
              value={values.category}
              direction={values.direction}
              taxonomy={taxonomy}
              disabled={disabled}
              required
              autoCategorized={values.autoCategorized && Boolean(values.category)}
              placeholder={opts.placeholder}
              onOpenSettings={onOpenSettings}
              onChange={form.pickCategory}
            />
          </div>
        );
      case "description":
        return (
          <label className="full-field">
            {opts.label ?? "Description"}
            <input
              name="description"
              placeholder={opts.placeholder}
              value={values.description}
              onChange={(event) => form.edit("description", event.target.value)}
              maxLength={1000}
              required={!opts.optional}
            />
          </label>
        );
    }
  }

  function renderCompactField(field: DraftFieldName): ReactNode {
    const opts = fieldOptions[field] ?? {};
    switch (field) {
      case "counterparty":
        return (
          <label className="chat-confirm-input-label is-wide">
            <span>{opts.label ?? "Counterparty"}</span>
            <input
              id={opts.id}
              name="counterparty"
              type="text"
              value={values.counterparty}
              maxLength={160}
              onChange={(event) => form.edit("counterparty", event.target.value)}
            />
          </label>
        );
      case "amount":
        return (
          <label className="chat-confirm-input-label">
            <span>{opts.label ?? "Amount"}</span>
            <input
              id={opts.id}
              name="amount"
              type="text"
              inputMode="decimal"
              value={values.amount}
              onChange={(event) => form.edit("amount", event.target.value)}
            />
          </label>
        );
      case "currency":
        return (
          <>
            <div className="chat-confirm-input-label">
              <span>{opts.label ?? "Currency"}</span>
              <GlassSelect
                compact
                ariaLabel="Draft currency"
                value={form.currency}
                options={currencyOptions}
                disabled={disabled}
                onChange={(next) => form.edit("currency", next)}
              />
            </div>
            {unsupportedNote("msg-error is-wide")}
            {form.fxPreview && (
              <div className="fx-preview-pill is-compact is-wide" role="status" aria-live="polite">
                <span className="fx-preview-dot" aria-hidden="true" />
                <span className="fx-preview-value">{form.fxPreview}</span>
              </div>
            )}
          </>
        );
      case "direction":
        return (
          <div className="chat-confirm-input-label">
            <span>{opts.label ?? "Direction"}</span>
            <GlassSelect
              compact
              ariaLabel="Draft direction"
              value={values.direction}
              options={opts.choices ?? DIRECTION_OPTIONS}
              disabled={disabled}
              onChange={(next) => form.edit("direction", next as DraftFormValues["direction"])}
            />
          </div>
        );
      case "status":
        return (
          <div className="chat-confirm-input-label">
            <span>{opts.label ?? "Status"}</span>
            <GlassSelect
              compact
              ariaLabel="Draft payment status"
              value={values.status}
              options={opts.choices ?? STATUS_OPTIONS}
              disabled={disabled}
              onChange={(next) => form.edit("status", next as DraftFormValues["status"])}
            />
          </div>
        );
      case "category":
        return (
          <div className="chat-confirm-input-label is-wide">
            <span>{opts.label ?? "Category"}</span>
            <CategoryPicker
              compact
              ariaLabel="Draft category"
              value={values.category}
              direction={values.direction}
              taxonomy={taxonomy}
              disabled={disabled}
              onOpenSettings={onOpenSettings}
              onChange={form.pickCategory}
            />
          </div>
        );
      case "description":
        return (
          <label className="chat-confirm-input-label is-wide">
            <span>{opts.label ?? "Description"}</span>
            <input
              id={opts.id}
              name="description"
              type="text"
              value={values.description}
              maxLength={1000}
              onChange={(event) => form.edit("description", event.target.value)}
            />
          </label>
        );
      default:
        return null;
    }
  }

  const render = compact ? renderCompactField : renderField;
  return (
    <>
      {fields.map((field) => (
        <Fragment key={field}>{render(field)}</Fragment>
      ))}
    </>
  );
}

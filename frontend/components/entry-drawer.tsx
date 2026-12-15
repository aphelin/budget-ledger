"use client";

import { useEffect, useId, useMemo, useRef, useState, type FormEvent } from "react";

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
  api,
  apiDelete,
  apiPatch,
  errorMessage,
  fileKindBadge,
  json,
  localMonth,
  money,
  normalizeAmountInput,
  originalUrl,
  todayIso,
  trapDialogFocusKeyDown,
  type Draft,
  type LedgerEntry,
} from "@/lib/ledger";
import { useToast } from "./toast";
import { useAnimatedPresence } from "./use-animated-presence";

const MONTH_RE = /^\d{4}-(0[1-9]|1[0-2])$/;

const DIRECTION_OPTIONS: GlassSelectOption[] = [
  { value: "expense", label: "Expense", dotColor: "var(--dot-rose, #be123c)", hint: "Money going out" },
  { value: "income", label: "Income", dotColor: "var(--dot-moss, #4d7c0f)", hint: "Money coming in" },
];

const STATUS_OPTIONS: GlassSelectOption[] = [
  { value: "paid", label: "Paid", dotColor: "var(--dot-moss, #4d7c0f)", hint: "Settled in cash flow" },
  { value: "open", label: "Open", dotColor: "var(--dot-ochre, #b45309)", hint: "Unpaid or pending" },
];

function computeFxPreview(
  amountRaw: string,
  fromCurr: string,
  baseCurr: string,
  fxRates?: Record<string, number>,
): string | null {
  const from = fromCurr.trim().toUpperCase();
  const base = baseCurr.trim().toUpperCase();
  if (!from || !base || from === base) return null;
  const normalized = normalizeAmountInput(amountRaw);
  const numeric = normalized ? Number(normalized) : Number.NaN;
  if (!Number.isFinite(numeric) || numeric <= 0) return null;
  const converted = convertAmountClientStrict(numeric, from, base, fxRates);
  if (converted === null) return null;
  return `${formatFxAmount(numeric, from)} → ${formatFxAmount(converted, base)}`;
}

function clean(value: string): string | null {
  const trimmed = value.trim();
  return trimmed || null;
}

function defaultDateForMonth(month: string): string {
  const currentMonth = localMonth();
  if (MONTH_RE.test(month) && month !== currentMonth) {
    return `${month}-01`;
  }
  return todayIso();
}

type InspectorTargetSnapshot = {
  documentId: string;
  filename: string;
  entry: LedgerEntry | null;
  excerpt: string | null;
  sourceText: string | null;
  subtitle: string | null;
  initialTab: "document" | "edit";
};

export type EntryInspectorDrawerProps = {
  open?: boolean;
  documentId?: string;
  filename?: string;
  entry?: LedgerEntry | null;
  excerpt?: string | null;
  sourceText?: string | null;
  subtitle?: string | null;
  initialTab?: "document" | "edit";
  currency: string;
  fxRates?: Record<string, number>;
  taxonomy?: readonly CategoryMainItem[];
  onOpenSettings?: () => void;
  onClose: () => void;
  onUpdated?: (entry: LedgerEntry) => void;
  onDeleted?: (entryId: string) => void;
};

export function EntryInspectorDrawer({
  open = true,
  documentId = "",
  filename = "",
  entry = null,
  excerpt = null,
  sourceText = null,
  subtitle = null,
  initialTab = "document",
  currency,
  fxRates,
  taxonomy,
  onOpenSettings,
  onClose,
  onUpdated,
  onDeleted,
}: EntryInspectorDrawerProps) {
  const directionId = useId();
  const statusId = useId();
  const currencyId = useId();
  const categoryInputId = useId();
  const issuedDateId = useId();
  const paidDateId = useId();

  const { toast } = useToast();
  const presence = useAnimatedPresence(open, 190);

  const incomingTarget: InspectorTargetSnapshot = {
    documentId,
    filename,
    entry,
    excerpt,
    sourceText,
    subtitle,
    initialTab,
  };
  const lastTargetRef = useRef<InspectorTargetSnapshot>(incomingTarget);
  if (open && documentId) {
    lastTargetRef.current = incomingTarget;
  }
  const displayTarget = open && documentId ? incomingTarget : lastTargetRef.current;

  const [activeEntry, setActiveEntry] = useState<LedgerEntry | null>(displayTarget.entry);
  const [activeTab, setActiveTab] = useState<"document" | "edit">(
    displayTarget.entry && displayTarget.initialTab === "edit" ? "edit" : "document",
  );

  const [direction, setDirection] = useState<"" | "income" | "expense">(
    displayTarget.entry?.direction ?? "",
  );
  const [status, setStatus] = useState<"" | "paid" | "open">(displayTarget.entry?.status ?? "");
  const [amount, setAmount] = useState(displayTarget.entry?.amount ?? "");
  const [curr, setCurr] = useState(
    (displayTarget.entry?.currency?.trim() || currency || "USD").toUpperCase(),
  );
  const [counterparty, setCounterparty] = useState(displayTarget.entry?.counterparty ?? "");
  const [reference, setReference] = useState(displayTarget.entry?.reference ?? "");
  const [category, setCategory] = useState(displayTarget.entry?.category ?? "");
  const [issuedOn, setIssuedOn] = useState(displayTarget.entry?.issued_on ?? "");
  const [paidOn, setPaidOn] = useState(displayTarget.entry?.paid_on ?? "");
  const [description, setDescription] = useState(displayTarget.entry?.description ?? "");

  const [saving, setSaving] = useState(false);
  const [markingPaid, setMarkingPaid] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [actionError, setActionError] = useState("");
  const [actionMessage, setActionMessage] = useState("");

  const busy = saving || markingPaid || deleting;
  const actionBusyRef = useRef(false);
  const targetKey = `${documentId}:${entry?.id ?? ""}:${initialTab}`;
  const prevTargetKeyRef = useRef<string>(targetKey);
  const wasOpenRef = useRef<boolean>(open);
  const sheetRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const focusOpenRef = useRef<boolean>(false);

  useEffect(() => {
    const isCurrentlyOpen = Boolean(open && documentId);
    if (isCurrentlyOpen && !focusOpenRef.current) {
      focusOpenRef.current = true;
      previousFocusRef.current =
        typeof document !== "undefined" && document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
      const timer = window.setTimeout(() => {
        const sheet = sheetRef.current;
        if (!sheet) return;
        const firstFocusable = sheet.querySelector<HTMLElement>(
          'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
        );
        (firstFocusable ?? sheet).focus();
      }, 30);
      return () => window.clearTimeout(timer);
    }

    if (!isCurrentlyOpen && focusOpenRef.current) {
      focusOpenRef.current = false;
      const prev = previousFocusRef.current;
      previousFocusRef.current = null;
      if (prev && prev.isConnected) {
        prev.focus();
      }
    }
  }, [open, documentId]);

  useEffect(() => {
    return () => {
      if (focusOpenRef.current) {
        focusOpenRef.current = false;
        const prev = previousFocusRef.current;
        previousFocusRef.current = null;
        if (prev && prev.isConnected) {
          prev.focus();
        }
      }
    };
  }, []);

  useEffect(() => {
    const wasOpen = wasOpenRef.current;
    wasOpenRef.current = open;
    if (!open || !documentId) return;

    const targetChanged = prevTargetKeyRef.current !== targetKey;
    if (!targetChanged && wasOpen) return;

    prevTargetKeyRef.current = targetKey;
    actionBusyRef.current = false;
    setActiveEntry(entry);
    setDirection(entry?.direction ?? "");
    setStatus(entry?.status ?? "");
    setAmount(entry?.amount ?? "");
    setCurr((entry?.currency?.trim() || currency || "USD").toUpperCase());
    setCounterparty(entry?.counterparty ?? "");
    setReference(entry?.reference ?? "");
    setCategory(entry?.category ?? "");
    setIssuedOn(entry?.issued_on ?? "");
    setPaidOn(entry?.paid_on ?? "");
    setDescription(entry?.description ?? "");
    setActiveTab(entry && initialTab === "edit" ? "edit" : "document");
    setConfirmingDelete(false);
    setDeleting(false);
    setSaving(false);
    setMarkingPaid(false);
    setActionError("");
    setActionMessage("");
    // Intentionally omit `currency` so live meta refreshes don't wipe unsaved edits while open
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, documentId, entry, initialTab, targetKey]);

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Tab") {
        trapDialogFocusKeyDown(event, sheetRef.current);
        return;
      }
      if (event.defaultPrevented) return;
      if (event.key === "Escape" && !busy) {
        onClose();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, busy, onClose]);

  const resolvedDocId = displayTarget.documentId;
  const resolvedFilename = displayTarget.filename;
  const resolvedExcerpt = displayTarget.excerpt;
  const resolvedSourceText = displayTarget.sourceText;
  const resolvedSubtitle = displayTarget.subtitle;

  const kind = fileKindBadge(resolvedFilename);
  const inlineUrl = resolvedDocId ? originalUrl(resolvedDocId) : "";
  const downloadUrl = resolvedDocId ? originalUrl(resolvedDocId, true) : "";

  const normalizedCurr = (curr.trim() || currency || "USD").toUpperCase();
  const currencySupported = isSupportedCurrency(normalizedCurr, fxRates);

  const currencyOptions = useMemo<GlassSelectOption[]>(() => {
    const code = normalizedCurr;
    if (!code || CURRENCY_SELECT_OPTIONS.some((opt) => opt.value === code)) {
      return CURRENCY_SELECT_OPTIONS;
    }
    return [{ value: code, label: `${code} (unsupported)` }, ...CURRENCY_SELECT_OPTIONS];
  }, [normalizedCurr]);

  const fxPreview = useMemo(
    () => (currencySupported ? computeFxPreview(amount, normalizedCurr, currency, fxRates) : null),
    [amount, normalizedCurr, currency, currencySupported, fxRates],
  );

  async function handleMarkAsPaid() {
    if (!activeEntry || busy || actionBusyRef.current) return;
    actionBusyRef.current = true;
    setActionError("");
    setActionMessage("");
    setMarkingPaid(true);
    const paidDate = todayIso();

    const payload: Draft = {
      direction: activeEntry.direction,
      status: "paid",
      counterparty: activeEntry.counterparty,
      reference: activeEntry.reference,
      description: activeEntry.description,
      category: activeEntry.category,
      amount: activeEntry.amount,
      currency: activeEntry.currency ?? currency,
      issued_on: activeEntry.issued_on,
      paid_on: paidDate,
      evidence: activeEntry.evidence,
    };

    try {
      const updated = await apiPatch<LedgerEntry>(
        "/entries/" + encodeURIComponent(activeEntry.id),
        payload,
      );
      setActiveEntry(updated);
      setStatus(updated.status ?? "paid");
      setPaidOn(updated.paid_on ?? paidDate);
      setActionMessage("Marked as paid.");
      const cpLabel = updated.counterparty || resolvedFilename;
      toast({
        tone: "success",
        title: "Marked as paid",
        description: `${cpLabel} · ${money(updated.amount, updated.currency ?? currency)}`,
      });
      onUpdated?.(updated);
    } catch (error) {
      const errText = errorMessage(error);
      setActionError(errText);
      toast({ tone: "warning", title: "Could not mark as paid", description: errText });
    } finally {
      actionBusyRef.current = false;
      setMarkingPaid(false);
    }
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeEntry || busy || actionBusyRef.current) return;
    if (!direction || !status) {
      setActionError("Choose both direction and payment status before saving.");
      return;
    }
    const normalizedAmount = normalizeAmountInput(amount);
    const numericAmount = normalizedAmount ? Number(normalizedAmount) : Number.NaN;
    if (!normalizedAmount || !Number.isFinite(numericAmount) || numericAmount <= 0) {
      setActionError("Enter a valid amount greater than zero before saving.");
      return;
    }
    if (!currencySupported) {
      setActionError(
        `${normalizedCurr} is not in the ${SUPPORTED_CURRENCY_COUNT} supported FX currencies. Choose a supported currency before saving.`,
      );
      return;
    }
    if (!clean(counterparty)) {
      setActionError("Enter a counterparty name before saving.");
      return;
    }
    if (!clean(issuedOn)) {
      setActionError("Choose an issued date before saving.");
      return;
    }
    if (status === "paid" && !clean(paidOn)) {
      setActionError("Choose a paid date before saving.");
      return;
    }
    if (!clean(description)) {
      setActionError("Enter a description before saving.");
      return;
    }
    setActionError("");
    setActionMessage("");
    actionBusyRef.current = true;
    setSaving(true);

    const payload: Draft = {
      direction: (clean(direction) as Draft["direction"]) ?? null,
      status: (clean(status) as Draft["status"]) ?? null,
      counterparty: clean(counterparty),
      reference: clean(reference),
      description: clean(description),
      category: clean(category),
      amount: normalizedAmount,
      currency: normalizedCurr,
      issued_on: clean(issuedOn),
      paid_on: status === "paid" ? clean(paidOn) : null,
      evidence: activeEntry.evidence ?? null,
    };

    try {
      const updated = await apiPatch<LedgerEntry>(
        "/entries/" + encodeURIComponent(activeEntry.id),
        payload,
      );
      setActiveEntry(updated);
      setAmount(updated.amount ?? "");
      setPaidOn(updated.paid_on ?? "");
      setActionMessage("Changes saved.");
      const cpLabel = updated.counterparty || resolvedFilename;
      toast({
        tone: "success",
        title: "Changes saved",
        description: `Updated ${cpLabel} · ${money(updated.amount, updated.currency ?? currency)}`,
      });
      onUpdated?.(updated);
    } catch (error) {
      const errText = errorMessage(error);
      setActionError(errText);
      toast({ tone: "warning", title: "Could not save changes", description: errText });
    } finally {
      actionBusyRef.current = false;
      setSaving(false);
    }
  }

  async function handleDelete() {
    if (!activeEntry || busy || actionBusyRef.current) return;
    actionBusyRef.current = true;
    setActionError("");
    setActionMessage("");
    setDeleting(true);

    const cpLabel = activeEntry.counterparty || resolvedFilename;
    const amtLabel = money(activeEntry.amount, activeEntry.currency ?? currency);

    try {
      await apiDelete<{ deleted: boolean; entry_id: string }>(
        "/entries/" + encodeURIComponent(activeEntry.id),
      );
      toast({
        tone: "danger",
        title: "Entry deleted",
        description: `Removed ${cpLabel} (${amtLabel}) from your ledger.`,
      });
      onDeleted?.(activeEntry.id);
      onClose();
    } catch (error) {
      const errText = errorMessage(error);
      setActionError(errText);
      toast({ tone: "warning", title: "Could not delete entry", description: errText });
      actionBusyRef.current = false;
      setDeleting(false);
    }
  }

  if (!presence.mounted || !resolvedDocId) return null;

  return (
    <div
      className="drawer-backdrop"
      data-state={presence.state}
      style={presence.state === "closing" ? { pointerEvents: "none" } : undefined}
      role="dialog"
      aria-modal="true"
      aria-label={"Document preview for " + resolvedFilename}
      onClick={(event) => {
        if (event.target === event.currentTarget && !busy && open) onClose();
      }}
    >
      <div ref={sheetRef} tabIndex={-1} className="drawer-sheet" data-state={presence.state}>
        <div className="drawer-grab-handle" aria-hidden="true" />
        <div className="drawer-head">
          <div className="drawer-title-wrap">
            <span className="kind-badge drawer-badge">{kind}</span>
            <h2>{resolvedFilename}</h2>
          </div>
          <button className="btn btn-ghost" type="button" disabled={busy} onClick={onClose}>
            Close
          </button>
        </div>

        {activeEntry && (
          <div className="drawer-tabs" role="tablist" aria-label="Inspector view">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "document"}
              className={"drawer-tab" + (activeTab === "document" ? " is-active" : "")}
              onClick={() => setActiveTab("document")}
            >
              Document
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "edit"}
              className={"drawer-tab" + (activeTab === "edit" ? " is-active" : "")}
              onClick={() => setActiveTab("edit")}
            >
              Edit entry
            </button>
          </div>
        )}

        {activeEntry && activeEntry.status === "open" && (
          <div className="drawer-quick-bar">
            <div className="drawer-quick-meta">
              <span className="status-pill is-open">Open</span>
              <span className="drawer-quick-summary">
                {activeEntry.counterparty || "Unpaid entry"} ·{" "}
                {money(activeEntry.amount, activeEntry.currency ?? currency)}
              </span>
            </div>
            <button
              type="button"
              className="btn btn-brand drawer-quick-btn"
              disabled={busy}
              onClick={handleMarkAsPaid}
            >
              {markingPaid ? "Updating…" : "Mark as paid"}
            </button>
          </div>
        )}

        <div className="drawer-body">
          {actionError && (
            <p className="msg-error" role="alert">
              {actionError}
            </p>
          )}
          {actionMessage && (
            <p className="msg-success" role="status">
              {actionMessage}
            </p>
          )}

          {activeTab === "document" || !activeEntry ? (
            <div className="drawer-panel" role="tabpanel" aria-label="Document preview">
              {resolvedSubtitle && <p className="qa-default-month">{resolvedSubtitle}</p>}

              {resolvedExcerpt && (
                <div className="evidence-callout">
                  <span className="evidence-label">Matched excerpt</span>
                  <p>{resolvedExcerpt}</p>
                </div>
              )}

              {kind === "IMG" ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img className="drawer-img" src={inlineUrl} alt={resolvedFilename} />
              ) : kind === "PDF" || kind === "TXT" ? (
                <iframe className="drawer-frame" src={inlineUrl} title={resolvedFilename} />
              ) : resolvedSourceText ? (
                <blockquote className="source-excerpt">{resolvedSourceText}</blockquote>
              ) : (
                <p className="qa-default-month">
                  {kind === "DOCX"
                    ? "Word files open after download. Save a local copy below to view it."
                    : "Inline preview is not available for this file type. Save a local copy below to view it."}
                </p>
              )}
            </div>
          ) : (
            <div className="drawer-panel" role="tabpanel" aria-label="Edit ledger entry">
              <form className="drawer-form" onSubmit={handleSave} aria-label="Edit entry form">
                <fieldset className="review-fields" disabled={busy}>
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
                      onChange={(next) => setDirection(next as typeof direction)}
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
                        if (typed === "paid" && !paidOn) {
                          setPaidOn(issuedOn || todayIso());
                        }
                      }}
                    />
                  </div>

                  <label>
                    Amount
                    <input
                      name="amount"
                      inputMode="decimal"
                      value={amount}
                      onChange={(event) => setAmount(event.target.value)}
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
                        setActionError("");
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
                      onChange={(event) => setCounterparty(event.target.value)}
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
                      onOpenSettings={onOpenSettings}
                      onChange={(next) => setCategory(next)}
                    />
                  </div>

                  <div className={"glass-field" + (status !== "paid" ? " full-field" : "")}>
                    <label htmlFor={issuedDateId}>Issued date</label>
                    <DatePicker
                      id={issuedDateId}
                      name="issued_on"
                      ariaLabel="Issued date"
                      value={issuedOn}
                      disabled={busy}
                      required
                      onChange={setIssuedOn}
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
                          onChange={setPaidOn}
                        />
                      </div>
                    </div>
                  )}

                  <label className="full-field">
                    Description
                    <input
                      name="description"
                      value={description}
                      onChange={(event) => setDescription(event.target.value)}
                      maxLength={1000}
                      required
                    />
                  </label>

                  <div className="full-field drawer-form-actions">
                    <button className="btn btn-dark" type="submit" disabled={busy}>
                      {saving ? "Saving…" : "Save changes"}
                    </button>
                  </div>
                </fieldset>
              </form>

              <div className="drawer-danger-zone">
                {!confirmingDelete ? (
                  <button
                    type="button"
                    className="btn btn-danger-ghost"
                    disabled={busy}
                    onClick={() => setConfirmingDelete(true)}
                  >
                    Delete entry
                  </button>
                ) : (
                  <div className="drawer-delete-confirm" role="alert">
                    <p className="drawer-delete-copy">
                      Delete this entry? Any linked upload moves back to pending review.
                    </p>
                    <div className="drawer-delete-actions">
                      <button
                        type="button"
                        className="btn btn-danger"
                        disabled={busy}
                        onClick={handleDelete}
                      >
                        {deleting ? "Deleting…" : "Confirm delete"}
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={busy}
                        onClick={() => setConfirmingDelete(false)}
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        {(activeTab === "document" || !activeEntry) && (
          <div className="drawer-foot">
            <a className="btn btn-secondary" href={inlineUrl} target="_blank" rel="noreferrer">
              Open in new tab
            </a>
            <a className="btn btn-dark" href={downloadUrl} download={resolvedFilename}>
              Download file
            </a>
          </div>
        )}
      </div>
    </div>
  );
}

export type ManualEntryDrawerProps = {
  open?: boolean;
  currency: string;
  fxRates?: Record<string, number>;
  defaultMonth: string;
  taxonomy?: readonly CategoryMainItem[];
  onOpenSettings?: () => void;
  onClose: () => void;
  onCreated: (entry: LedgerEntry) => void;
};

export function ManualEntryDrawer({
  open = true,
  currency,
  fxRates,
  defaultMonth,
  taxonomy,
  onOpenSettings,
  onClose,
  onCreated,
}: ManualEntryDrawerProps) {
  const directionId = useId();
  const statusId = useId();
  const currencyId = useId();
  const categoryInputId = useId();
  const issuedDateId = useId();
  const paidDateId = useId();
  const initialDate = defaultDateForMonth(defaultMonth);

  const { toast } = useToast();
  const presence = useAnimatedPresence(open, 190);

  const [direction, setDirection] = useState<"expense" | "income">("expense");
  const [status, setStatus] = useState<"paid" | "open">("paid");
  const [curr, setCurr] = useState(currency);
  const [issuedOn, setIssuedOn] = useState(initialDate);
  const [paidOn, setPaidOn] = useState(initialDate);
  const [counterparty, setCounterparty] = useState("");
  const [category, setCategory] = useState("");
  const [categoryTouched, setCategoryTouched] = useState(false);
  const [autoCategorized, setAutoCategorized] = useState(false);
  const [amount, setAmount] = useState("");
  const [reference, setReference] = useState("");
  const [description, setDescription] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");

  const submittingRef = useRef(false);
  const wasOpenRef = useRef<boolean>(open);
  const sheetRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const focusOpenRef = useRef<boolean>(false);

  useEffect(() => {
    if (open && !focusOpenRef.current) {
      focusOpenRef.current = true;
      previousFocusRef.current =
        typeof document !== "undefined" && document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
      const timer = window.setTimeout(() => {
        const sheet = sheetRef.current;
        if (!sheet) return;
        const firstFocusable = sheet.querySelector<HTMLElement>(
          'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
        );
        (firstFocusable ?? sheet).focus();
      }, 30);
      return () => window.clearTimeout(timer);
    }

    if (!open && focusOpenRef.current) {
      focusOpenRef.current = false;
      const prev = previousFocusRef.current;
      previousFocusRef.current = null;
      if (prev && prev.isConnected) {
        prev.focus();
      }
    }
  }, [open]);

  useEffect(() => {
    return () => {
      if (focusOpenRef.current) {
        focusOpenRef.current = false;
        const prev = previousFocusRef.current;
        previousFocusRef.current = null;
        if (prev && prev.isConnected) {
          prev.focus();
        }
      }
    };
  }, []);

  useEffect(() => {
    const wasOpen = wasOpenRef.current;
    wasOpenRef.current = open;
    if (open && !wasOpen) {
      const nextDate = defaultDateForMonth(defaultMonth);
      submittingRef.current = false;
      setDirection("expense");
      setStatus("paid");
      setCurr((currency || "USD").toUpperCase());
      setIssuedOn(nextDate);
      setPaidOn(nextDate);
      setCounterparty("");
      setCategory("");
      setCategoryTouched(false);
      setAutoCategorized(false);
      setAmount("");
      setReference("");
      setDescription("");
      setSubmitting(false);
      setSubmitError("");
    }
  }, [open, currency, defaultMonth]);

  const normalizedCurr = (curr.trim() || currency || "USD").toUpperCase();
  const currencySupported = isSupportedCurrency(normalizedCurr, fxRates);

  const currencyOptions = useMemo<GlassSelectOption[]>(() => {
    const code = normalizedCurr;
    if (!code || CURRENCY_SELECT_OPTIONS.some((opt) => opt.value === code)) {
      return CURRENCY_SELECT_OPTIONS;
    }
    return [{ value: code, label: `${code} (unsupported)` }, ...CURRENCY_SELECT_OPTIONS];
  }, [normalizedCurr]);

  const fxPreview = useMemo(
    () => (currencySupported ? computeFxPreview(amount, normalizedCurr, currency, fxRates) : null),
    [amount, normalizedCurr, currency, currencySupported, fxRates],
  );

  function syncAutoCategory(
    nextCounterparty: string,
    nextDescription: string,
    nextDirection: "expense" | "income",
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

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Tab") {
        trapDialogFocusKeyDown(event, sheetRef.current);
        return;
      }
      if (event.defaultPrevented) return;
      if (event.key === "Escape" && !submitting) {
        onClose();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, submitting, onClose]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting || submittingRef.current) return;
    const normalizedAmount = normalizeAmountInput(amount);
    const numericAmount = normalizedAmount ? Number(normalizedAmount) : Number.NaN;
    if (!normalizedAmount || !Number.isFinite(numericAmount) || numericAmount <= 0) {
      setSubmitError("Enter a valid amount greater than zero before adding the entry.");
      return;
    }
    if (!currencySupported) {
      setSubmitError(
        `${normalizedCurr} is not in the ${SUPPORTED_CURRENCY_COUNT} supported FX currencies. Choose a supported currency before saving.`,
      );
      return;
    }
    if (!clean(counterparty)) {
      setSubmitError("Enter a counterparty name before adding the entry.");
      return;
    }
    if (!clean(issuedOn)) {
      setSubmitError("Choose an issued date before adding the entry.");
      return;
    }
    if (status === "paid" && !clean(paidOn)) {
      setSubmitError("Choose a paid date before adding the entry.");
      return;
    }
    if (!clean(description)) {
      setSubmitError("Enter a description before adding the entry.");
      return;
    }
    setSubmitError("");
    submittingRef.current = true;
    setSubmitting(true);

    const payload: Draft = {
      direction,
      status,
      counterparty: clean(counterparty),
      reference: clean(reference),
      description: clean(description),
      category: clean(category),
      amount: normalizedAmount,
      currency: normalizedCurr,
      issued_on: clean(issuedOn),
      paid_on: status === "paid" ? clean(paidOn) : null,
      evidence: null,
    };

    try {
      const created = await api<LedgerEntry>("/entries", json(payload));
      const cpLabel = created.counterparty || created.description || "Manual entry";
      toast({
        tone: "success",
        title: "Entry added",
        description: `Saved ${cpLabel} · ${money(created.amount, created.currency ?? currency)}`,
      });
      onCreated(created);
    } catch (error) {
      const errText = errorMessage(error);
      setSubmitError(errText);
      toast({ tone: "warning", title: "Could not add entry", description: errText });
      submittingRef.current = false;
      setSubmitting(false);
    }
  }

  if (!presence.mounted) return null;

  return (
    <div
      className="drawer-backdrop"
      data-state={presence.state}
      style={presence.state === "closing" ? { pointerEvents: "none" } : undefined}
      role="dialog"
      aria-modal="true"
      aria-label="Add manual ledger entry"
      onClick={(event) => {
        if (event.target === event.currentTarget && !submitting && open) onClose();
      }}
    >
      <div ref={sheetRef} tabIndex={-1} className="drawer-sheet" data-state={presence.state}>
        <div className="drawer-grab-handle" aria-hidden="true" />
        <div className="drawer-head">
          <div className="drawer-title-wrap">
            <span className="kind-badge drawer-badge">Manual</span>
            <h2>Add manual entry</h2>
          </div>
          <button className="btn btn-ghost" type="button" disabled={submitting} onClick={onClose}>
            Close
          </button>
        </div>

        <form className="drawer-form drawer-form-shell" onSubmit={handleSubmit}>
          <div className="drawer-body">
            <p className="qa-default-month">
              Add an income or expense entry by hand without uploading a file.
            </p>

            {submitError && (
              <p className="msg-error" role="alert">
                {submitError}
              </p>
            )}

            <fieldset className="review-fields" disabled={submitting}>
              <div className="glass-field">
                <label htmlFor={directionId}>Direction</label>
                <GlassSelect
                  id={directionId}
                  name="direction"
                  ariaLabel="Direction"
                  value={direction}
                  options={DIRECTION_OPTIONS}
                  disabled={submitting}
                  required
                  onChange={(next) => {
                    const typed = next as "expense" | "income";
                    setDirection(typed);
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
                  disabled={submitting}
                  required
                  onChange={(next) => {
                    const typed = next as "paid" | "open";
                    setStatus(typed);
                    if (typed === "paid" && !paidOn) {
                      setPaidOn(issuedOn || todayIso());
                    }
                  }}
                />
              </div>

              <label>
                Amount
                <input
                  name="amount"
                  inputMode="decimal"
                  placeholder="0.00"
                  value={amount}
                  onChange={(event) => setAmount(event.target.value)}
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
                  disabled={submitting}
                  required
                  onChange={(next) => {
                    setCurr(next.toUpperCase());
                    setSubmitError("");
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
                  placeholder="Vendor or client name"
                  value={counterparty}
                  onChange={(event) => {
                    const next = event.target.value;
                    setCounterparty(next);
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
                  placeholder="Invoice or receipt # (optional)"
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
                  disabled={submitting}
                  required
                  onChange={setIssuedOn}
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
                      disabled={submitting}
                      required
                      quickAction={
                        issuedOn && paidOn !== issuedOn
                          ? { label: "Use issued date", value: issuedOn }
                          : null
                      }
                      onChange={setPaidOn}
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
                  disabled={submitting}
                  required
                  autoCategorized={Boolean(autoCategorized && category)}
                  placeholder={
                    direction === "income"
                      ? "e.g. salary, revenue, freelance"
                      : "e.g. groceries, fuel, software"
                  }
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
                  placeholder="Short note on what this payment covers"
                  value={description}
                  onChange={(event) => {
                    const next = event.target.value;
                    setDescription(next);
                    syncAutoCategory(counterparty, next, direction);
                  }}
                  maxLength={1000}
                  required
                />
              </label>
            </fieldset>
          </div>

          <div className="drawer-foot">
            <button className="btn btn-secondary" type="button" disabled={submitting} onClick={onClose}>
              Cancel
            </button>
            <button className="btn btn-dark" type="submit" disabled={submitting}>
              {submitting ? "Saving…" : "Add entry"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

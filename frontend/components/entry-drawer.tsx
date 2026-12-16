"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

import type { CategoryMainItem } from "@/lib/categories";
import { ENTRY_CHECKS, draftFormValues, useDraftForm } from "@/lib/draft-form";
import { DraftFields } from "./draft-fields";
import {
  api,
  apiDelete,
  apiPatch,
  errorMessage,
  fileKindBadge,
  json,
  localMonth,
  money,
  originalUrl,
  todayIso,
  trapDialogFocusKeyDown,
  type Draft,
  type LedgerEntry,
} from "@/lib/ledger";
import { useToast } from "./toast";
import { useAnimatedPresence, type PresenceState } from "./use-animated-presence";

const MONTH_RE = /^\d{4}-(0[1-9]|1[0-2])$/;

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

// Counts how often `open` has switched on, so every opening can mount a fresh form.
function useOpenCount(open: boolean): number {
  const [count, setCount] = useState(open ? 1 : 0);
  const [wasOpen, setWasOpen] = useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) setCount(count + 1);
  }
  return count;
}

export function EntryInspectorDrawer({
  open = true,
  documentId = "",
  filename = "",
  entry = null,
  excerpt = null,
  sourceText = null,
  subtitle = null,
  initialTab = "document",
  ...sheetProps
}: EntryInspectorDrawerProps) {
  const presence = useAnimatedPresence(open, 190);
  const openCount = useOpenCount(open);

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

  if (!presence.mounted || !displayTarget.documentId) return null;

  // Keyed per opening and per entry, so unsaved edits never carry over to another target.
  const sheetKey = [
    openCount,
    displayTarget.documentId,
    displayTarget.entry?.id ?? "",
    displayTarget.initialTab,
  ].join(":");
  return (
    <InspectorSheet
      key={sheetKey}
      {...sheetProps}
      open={open}
      presenceState={presence.state}
      displayTarget={displayTarget}
    />
  );
}

type InspectorSheetProps = Omit<
  EntryInspectorDrawerProps,
  "open" | "documentId" | "filename" | "entry" | "excerpt" | "sourceText" | "subtitle" | "initialTab"
> & {
  open: boolean;
  presenceState: PresenceState;
  displayTarget: InspectorTargetSnapshot;
};

function InspectorSheet({
  open,
  presenceState,
  displayTarget,
  currency,
  fxRates,
  taxonomy,
  onOpenSettings,
  onClose,
  onUpdated,
  onDeleted,
}: InspectorSheetProps) {
  const { toast } = useToast();

  const [activeEntry, setActiveEntry] = useState<LedgerEntry | null>(displayTarget.entry);
  const [activeTab, setActiveTab] = useState<"document" | "edit">(
    displayTarget.entry && displayTarget.initialTab === "edit" ? "edit" : "document",
  );
  const form = useDraftForm(draftFormValues(displayTarget.entry, currency), { currency, fxRates });

  const [saving, setSaving] = useState(false);
  const [markingPaid, setMarkingPaid] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [actionMessage, setActionMessage] = useState("");

  const busy = saving || markingPaid || deleting;
  const actionBusyRef = useRef(false);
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

  async function handleMarkAsPaid() {
    if (!activeEntry || busy || actionBusyRef.current) return;
    actionBusyRef.current = true;
    form.setError("");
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
      form.update({ status: updated.status ?? "paid", paidOn: updated.paid_on ?? paidDate });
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
      form.setError(errText);
      toast({ tone: "warning", title: "Could not mark as paid", description: errText });
    } finally {
      actionBusyRef.current = false;
      setMarkingPaid(false);
    }
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeEntry || busy || actionBusyRef.current) return;
    if (!form.validate(ENTRY_CHECKS, "saving")) return;
    setActionMessage("");
    actionBusyRef.current = true;
    setSaving(true);

    const payload: Draft = { ...form.toPayload(), evidence: activeEntry.evidence ?? null };

    try {
      const updated = await apiPatch<LedgerEntry>(
        "/entries/" + encodeURIComponent(activeEntry.id),
        payload,
      );
      setActiveEntry(updated);
      form.update({ amount: updated.amount ?? "", paidOn: updated.paid_on ?? "" });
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
      form.setError(errText);
      toast({ tone: "warning", title: "Could not save changes", description: errText });
    } finally {
      actionBusyRef.current = false;
      setSaving(false);
    }
  }

  async function handleDelete() {
    if (!activeEntry || busy || actionBusyRef.current) return;
    actionBusyRef.current = true;
    form.setError("");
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
      form.setError(errText);
      toast({ tone: "warning", title: "Could not delete entry", description: errText });
      actionBusyRef.current = false;
      setDeleting(false);
    }
  }

  return (
    <div
      className="drawer-backdrop"
      data-state={presenceState}
      style={presenceState === "closing" ? { pointerEvents: "none" } : undefined}
      role="dialog"
      aria-modal="true"
      aria-label={"Document preview for " + resolvedFilename}
      onClick={(event) => {
        if (event.target === event.currentTarget && !busy && open) onClose();
      }}
    >
      <div ref={sheetRef} tabIndex={-1} className="drawer-sheet" data-state={presenceState}>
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
          {form.error && (
            <p className="msg-error" role="alert">
              {form.error}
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
                  <DraftFields
                    form={form}
                    fields={[
                      "direction",
                      "status",
                      "amount",
                      "currency",
                      "counterparty",
                      "reference",
                      "category",
                      "dates",
                      "description",
                    ]}
                    disabled={busy}
                    taxonomy={taxonomy}
                    onOpenSettings={onOpenSettings}
                    fieldOptions={{
                      direction: { placeholder: "Choose direction" },
                      status: { placeholder: "Choose status" },
                    }}
                  />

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

export function ManualEntryDrawer({ open = true, ...sheetProps }: ManualEntryDrawerProps) {
  const presence = useAnimatedPresence(open, 190);
  const openCount = useOpenCount(open);
  if (!presence.mounted) return null;
  // A fresh form per opening, so a cancelled draft never reappears.
  return (
    <ManualEntrySheet
      key={openCount}
      {...sheetProps}
      open={open}
      presenceState={presence.state}
    />
  );
}

type ManualEntrySheetProps = Omit<ManualEntryDrawerProps, "open"> & {
  open: boolean;
  presenceState: PresenceState;
};

function ManualEntrySheet({
  open,
  presenceState,
  currency,
  fxRates,
  defaultMonth,
  taxonomy,
  onOpenSettings,
  onClose,
  onCreated,
}: ManualEntrySheetProps) {
  const { toast } = useToast();

  const initialDate = defaultDateForMonth(defaultMonth);
  const form = useDraftForm(
    {
      ...draftFormValues(null, currency),
      direction: "expense",
      status: "paid",
      issuedOn: initialDate,
      paidOn: initialDate,
    },
    { currency, fxRates },
  );
  const [submitting, setSubmitting] = useState(false);

  const submittingRef = useRef(false);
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
    if (!form.validate(ENTRY_CHECKS, "adding the entry")) return;
    submittingRef.current = true;
    setSubmitting(true);

    try {
      const created = await api<LedgerEntry>("/entries", json(form.toPayload()));
      const cpLabel = created.counterparty || created.description || "Manual entry";
      toast({
        tone: "success",
        title: "Entry added",
        description: `Saved ${cpLabel} · ${money(created.amount, created.currency ?? currency)}`,
      });
      onCreated(created);
    } catch (error) {
      const errText = errorMessage(error);
      form.setError(errText);
      toast({ tone: "warning", title: "Could not add entry", description: errText });
      submittingRef.current = false;
      setSubmitting(false);
    }
  }

  return (
    <div
      className="drawer-backdrop"
      data-state={presenceState}
      style={presenceState === "closing" ? { pointerEvents: "none" } : undefined}
      role="dialog"
      aria-modal="true"
      aria-label="Add manual ledger entry"
      onClick={(event) => {
        if (event.target === event.currentTarget && !submitting && open) onClose();
      }}
    >
      <div ref={sheetRef} tabIndex={-1} className="drawer-sheet" data-state={presenceState}>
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

            {form.error && (
              <p className="msg-error" role="alert">
                {form.error}
              </p>
            )}

            <fieldset className="review-fields" disabled={submitting}>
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
                disabled={submitting}
                taxonomy={taxonomy}
                onOpenSettings={onOpenSettings}
                fieldOptions={{
                  amount: { placeholder: "0.00" },
                  counterparty: { placeholder: "Vendor or client name" },
                  reference: { placeholder: "Invoice or receipt # (optional)" },
                  category: {
                    placeholder:
                      form.values.direction === "income"
                        ? "e.g. salary, revenue, freelance"
                        : "e.g. groceries, fuel, software",
                  },
                  description: { placeholder: "Short note on what this payment covers" },
                }}
              />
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

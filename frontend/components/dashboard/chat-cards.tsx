"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { CategoryIcon, getCategoryMeta, type CategoryMainItem } from "@/lib/categories";
import {
  draftFormValues,
  fallbackCategory,
  recurringDraft,
  toDraftPayload,
  useDraftForm,
  type DraftFormValues,
} from "@/lib/draft-form";
import { DatePicker } from "../date-picker";
import { DraftFields } from "../draft-fields";
import { GlassSelect } from "../glass-select";
import {
  fileKindBadge,
  formatCadenceLabelClient,
  formatCents,
  money,
  monthLabel,
  normalizeAmountInput,
  originalUrl,
  toCents,
  todayIso,
  totalUnpaid,
  type Answer,
  type CadenceUnit,
  type Draft,
  type ProposedAction,
} from "@/lib/ledger";
import { CheckCircleIcon, EditPencilIcon, SubscriptionNavIcon } from "../nav-icons";
import { SubscriptionSummaryChatCard } from "../subscription-chat-card";
import {
  ACTION_TYPE_META,
  CHAT_CADENCE_OPTIONS,
  DIRECTION_SELECT_OPTIONS,
  STATUS_SELECT_OPTIONS,
  budgetsBlockBatch,
  convertedBaseHint,
  deriveMonthlyBreakdown,
  formatCardDate,
  monthPattern,
  parseAnswerBlocks,
} from "./helpers";
import type { ChatActionBatchState, ChatConfirmationState } from "./types";

function renderInlineBold(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={idx}>{part.slice(2, -2)}</strong>;
    }
    return <span key={idx}>{part}</span>;
  });
}

export function AssistantAnswerText({ text }: { text: string }) {
  const blocks = parseAnswerBlocks(text);
  if (blocks.length === 0) return null;
  if (blocks.length === 1 && blocks[0].kind === "paragraph") {
    return <p className="qa-answer-text">{renderInlineBold(blocks[0].text)}</p>;
  }
  return (
    <div className="qa-answer-text qa-answer-rich">
      {blocks.map((block, idx) => {
        if (block.kind === "ul") {
          return (
            <ul className="qa-answer-list" key={idx}>
              {block.items.map((item, itemIdx) => (
                <li className="qa-answer-list-item" key={itemIdx}>
                  {renderInlineBold(item)}
                </li>
              ))}
            </ul>
          );
        }
        if (block.kind === "ol") {
          return (
            <ol className="qa-answer-list is-ordered" key={idx}>
              {block.items.map((item, itemIdx) => (
                <li className="qa-answer-list-item" key={itemIdx}>
                  {renderInlineBold(item)}
                </li>
              ))}
            </ol>
          );
        }
        return (
          <p className="qa-answer-paragraph" key={idx}>
            {renderInlineBold(block.text)}
          </p>
        );
      })}
    </div>
  );
}

export function AssistantMessageContent({
  data,
  activeCurrency,
  fxRates,
  onPreviewCitation,
  onOpenSubscriptions,
}: {
  data: Answer;
  activeCurrency: string;
  fxRates?: Record<string, number>;
  onPreviewCitation: (documentId: string, filename: string, excerpt: string) => void;
  onOpenSubscriptions?: () => void;
}) {
  const hasStats = Boolean(data.summary);
  const hasCitations = data.citations.length > 0;
  const summaryCurrency = data.summary?.currency ?? activeCurrency ?? "USD";
  const breakdownRows = data.summary ? deriveMonthlyBreakdown(data.summary) : [];
  const rawPeriodTag = data.summary
    ? (data.summary.range_label ??
      (data.summary.all_time ? "All time" : monthLabel(data.summary.month)))
    : null;
  const periodTagLabel =
    data.summary?.all_time &&
    breakdownRows.length === 1 &&
    rawPeriodTag === (breakdownRows[0].label || monthLabel(breakdownRows[0].month))
      ? "All time"
      : rawPeriodTag;

  return (
    <>
      {data.summary && periodTagLabel && (
        <div className="qa-answer-meta">
          <span className="qa-month-tag">{periodTagLabel}</span>
        </div>
      )}

      {data.answer && <AssistantAnswerText text={data.answer} />}

      {data.subscriptions_overview && (
        <SubscriptionSummaryChatCard
          overview={data.subscriptions_overview}
          currency={summaryCurrency}
          onOpenSubscriptions={onOpenSubscriptions}
        />
      )}

      {hasStats && data.summary && (
        <>
          <dl className="qa-mini-totals">
            <div>
              <dt>Cash in</dt>
              <dd className="qa-mini-in">{money(data.summary.income, data.summary.currency)}</dd>
            </div>
            <div>
              <dt>Cash out</dt>
              <dd>{money(data.summary.expenses, data.summary.currency)}</dd>
            </div>
            <div>
              <dt>Open</dt>
              <dd className="qa-mini-open">
                {
                  totalUnpaid(
                    data.summary.open_income,
                    data.summary.open_expenses,
                    data.summary.currency,
                  ).formatted
                }
              </dd>
            </div>
          </dl>

          {breakdownRows.length > 0 && (
            <div className="qa-breakdown" role="region" aria-label="Monthly breakdown">
              <div className="qa-breakdown-head">
                <span className="qa-breakdown-title">Monthly breakdown</span>
                <span className="qa-breakdown-count">
                  {breakdownRows.length === 1 ? "1 month" : `${breakdownRows.length} months`}
                </span>
              </div>
              <ul className="qa-breakdown-list">
                {breakdownRows.map((row) => {
                  const rowInCents = toCents(row.income);
                  const rowOutCents = toCents(row.expenses);
                  const rowOpenCents = toCents(row.open_income) + toCents(row.open_expenses);
                  return (
                    <li className="qa-breakdown-row" key={row.month}>
                      <div className="qa-breakdown-left">
                        <span className="qa-breakdown-month">
                          {row.label || monthLabel(row.month)}
                        </span>
                        <span className="qa-breakdown-meta">
                          {row.count === 1 ? "1 entry" : `${row.count} entries`}
                        </span>
                      </div>
                      <div className="qa-breakdown-amounts">
                        {rowInCents > 0 && (
                          <span className="qa-bd-in">
                            +{money(row.income, summaryCurrency)}
                          </span>
                        )}
                        {(rowOutCents > 0 || (rowInCents === 0 && rowOpenCents === 0)) && (
                          <span className="qa-bd-out">
                            {money(row.expenses, summaryCurrency)}
                          </span>
                        )}
                        {rowOpenCents > 0 && (
                          <span className="qa-bd-open">
                            {formatCents(rowOpenCents, summaryCurrency)} open
                          </span>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}

          <div className="qa-entries-region" role="region" aria-label="Approved entries">
            {data.summary.entries.length > 0 ? (
              data.summary.entries.map((entry) => {
                const baseHint = convertedBaseHint(entry, summaryCurrency, fxRates);
                const entryDateIso = entry.paid_on ?? entry.issued_on;
                return (
                  <div className="qa-entry-row" key={entry.id}>
                    <div className="qa-entry-ident">
                      <a href={originalUrl(entry.document_id)} target="_blank" rel="noreferrer">
                        {entry.counterparty ?? entry.description ?? "View original"}
                      </a>
                      {entryDateIso && <span className="qa-entry-date">{entryDateIso}</span>}
                    </div>
                    {baseHint ? (
                      <span className="qa-entry-amt-wrap">
                        <span className="qa-entry-amt">{money(entry.amount, entry.currency)}</span>
                        <span className="fx-base-pill">{baseHint}</span>
                      </span>
                    ) : (
                      <span className="qa-entry-amt">{money(entry.amount, entry.currency)}</span>
                    )}
                  </div>
                );
              })
            ) : (
              <p className="qa-empty-match">No approved entries matched this question.</p>
            )}
          </div>
        </>
      )}

      {hasCitations && (
        <ol className="qa-citations" aria-label="Document sources">
          {data.citations.map((citation, index) => (
            <li className="citation-row" key={citation.document_id + citation.label + index}>
              <div className="citation-chip-bar">
                <a
                  className="citation-pill"
                  href={originalUrl(citation.document_id)}
                  target="_blank"
                  rel="noreferrer"
                >
                  <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                    <path
                      d="M4 2h5.2L12.5 5.3V13a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z"
                      stroke="currentColor"
                      strokeWidth="1.4"
                      strokeLinejoin="round"
                    />
                  </svg>
                  {citation.filename}
                </a>
                <button
                  type="button"
                  className="view-file-btn"
                  onClick={() =>
                    onPreviewCitation(citation.document_id, citation.filename, citation.excerpt)
                  }
                >
                  Preview
                </button>
              </div>
              {citation.excerpt && (
                <blockquote className="citation-excerpt">{citation.excerpt}</blockquote>
              )}
            </li>
          ))}
        </ol>
      )}
    </>
  );
}

// The card edits one date: the paid date of a paid draft, else the issued date.
function chatDate(draft: Draft | null): string {
  return draft?.paid_on ?? draft?.issued_on ?? todayIso();
}

function chatFormValues(draft: Draft | null, currency: string): DraftFormValues {
  return {
    ...draftFormValues(draft, currency),
    direction: draft?.direction ?? "expense",
    status: draft?.status ?? "paid",
    description: draft?.description ?? draft?.counterparty ?? "",
  };
}

type ChatCardExtras = {
  dateVal: string;
  dateEdited: boolean;
  isRecurring: boolean;
  cadenceUnit: CadenceUnit;
  cadenceInterval: number;
};

export function ChatConfirmCard({
  msgId,
  confirmation,
  currency,
  fxRates,
  taxonomy,
  activeMonth,
  busy,
  onConfirm,
  onReject,
  onDraftEdit,
  onPreview,
  onJumpToMonth,
  onOpenSettings,
}: {
  msgId: string;
  confirmation: ChatConfirmationState;
  currency: string;
  fxRates?: Record<string, number>;
  taxonomy?: readonly CategoryMainItem[];
  activeMonth: string;
  busy: boolean;
  onConfirm: (msgId: string, docId: string, draft: Draft) => Promise<boolean | void>;
  onReject: (msgId: string, docId: string) => Promise<void>;
  onDraftEdit?: (msgId: string, draft: Draft) => void;
  onPreview: (docId: string, filename: string, excerpt: string) => void;
  onJumpToMonth: (targetMonth: string) => void;
  onOpenSettings?: () => void;
}) {
  const doc = confirmation.document;
  const rawDraft = doc.draft;

  const [editing, setEditing] = useState(false);
  const form = useDraftForm(chatFormValues(rawDraft, currency), {
    currency,
    fxRates,
    categoryFallback: "entry",
    onEdit: (values) => emitDraft(values),
  });
  const { values } = form;
  const [dateVal, setDateVal] = useState(() => chatDate(rawDraft));
  const [dateEdited, setDateEdited] = useState(false);
  const [isRecurring, setIsRecurring] = useState(Boolean(rawDraft?.is_recurring));
  const [cadenceUnit, setCadenceUnit] = useState<CadenceUnit>(rawDraft?.cadence_unit ?? "month");
  const [cadenceInterval, setCadenceInterval] = useState<number>(rawDraft?.cadence_interval ?? 1);
  const lastEmittedDraftRef = useRef<Draft | null>(null);

  const { reset } = form;
  useEffect(() => {
    if (doc.draft && doc.draft === lastEmittedDraftRef.current) {
      return;
    }
    const nextDraft = doc.draft;
    reset(chatFormValues(nextDraft, currency));
    setDateVal(chatDate(nextDraft));
    setDateEdited(false);
    setIsRecurring(Boolean(nextDraft?.is_recurring));
    setCadenceUnit(nextDraft?.cadence_unit ?? "month");
    setCadenceInterval(nextDraft?.cadence_interval ?? 1);
  }, [doc.id, doc.draft, currency, reset]);

  function buildDraft(fields: DraftFormValues, extras: ChatCardExtras): Draft {
    const date = extras.dateVal.trim() || null;
    const issuedOn =
      extras.dateEdited || fields.status === "open" || !rawDraft?.issued_on
        ? (date ?? rawDraft?.issued_on ?? null)
        : rawDraft.issued_on;
    const paidOn = fields.status === "paid" ? date : null;
    return {
      ...toDraftPayload(fields, { currency, fxRates }),
      reference: rawDraft?.reference ?? null,
      issued_on: issuedOn,
      paid_on: paidOn,
      evidence: rawDraft?.evidence ?? null,
      ...recurringDraft(
        extras.isRecurring,
        extras.cadenceUnit,
        {
          interval: extras.cadenceInterval,
          billingDay: rawDraft?.billing_day ?? null,
          billingMonth: rawDraft?.billing_month ?? null,
        },
        paidOn ?? issuedOn ?? todayIso(),
      ),
    };
  }

  // The conversation holds the unsaved edits, amount as typed, so a remounted card shows them.
  function emitDraft(fields: DraftFormValues, changes: Partial<ChatCardExtras> = {}) {
    if (!onDraftEdit) return;
    const extras = { dateVal, dateEdited, isRecurring, cadenceUnit, cadenceInterval, ...changes };
    const nextDraft = { ...buildDraft(fields, extras), amount: fields.amount.trim() || null };
    lastEmittedDraftRef.current = nextDraft;
    onDraftEdit(msgId, nextDraft);
  }

  const catMeta = getCategoryMeta(values.category, values.direction || null, taxonomy);
  const isPending = confirmation.status === "pending";
  const isSaving = confirmation.status === "saving";
  const isApproved = confirmation.status === "approved";
  const isRejected = confirmation.status === "rejected";

  const cardBaseHint = useMemo(() => {
    if (!form.currencySupported) return null;
    const normalized = normalizeAmountInput(values.amount);
    if (!normalized) return null;
    return convertedBaseHint({ amount: normalized, currency: form.currency }, currency, fxRates);
  }, [values.amount, form.currency, currency, form.currencySupported, fxRates]);

  function handleConfirm() {
    if (isSaving) return;
    if (!form.validate(["amount", "currency"], "saving")) {
      setEditing(true);
      return;
    }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(dateVal.trim())) {
      setEditing(true);
      form.setError("Choose a valid date (YYYY-MM-DD).");
      return;
    }
    const draft = buildDraft(values, {
      dateVal,
      dateEdited,
      isRecurring,
      cadenceUnit,
      cadenceInterval,
    });
    const counterparty = draft.counterparty ?? draft.description ?? doc.filename;
    const finalDraft: Draft = {
      ...draft,
      counterparty,
      description: draft.description ?? counterparty,
      category: draft.category ?? fallbackCategory(values.direction, "entry"),
    };

    lastEmittedDraftRef.current = finalDraft;
    onDraftEdit?.(msgId, finalDraft);
    setEditing(false);
    void onConfirm(msgId, doc.id, finalDraft);
  }

  const cleanCounterpartyTitle = values.counterparty.trim() || "Untitled counterparty";
  const cleanDescriptionSub = values.description.trim();
  const showDescSubtitle =
    Boolean(cleanDescriptionSub) &&
    cleanDescriptionSub.toLowerCase() !== cleanCounterpartyTitle.toLowerCase();

  return (
    <div
      className={
        "chat-confirm-card" +
        (isApproved ? " is-approved" : isRejected ? " is-rejected" : "") +
        (editing ? " is-editing" : "")
      }
      data-doc-id={doc.id}
    >
      <div className="chat-confirm-head">
        <div className="chat-confirm-file">
          <span className="kind-badge">{fileKindBadge(doc.filename)}</span>
          <span className="chat-confirm-filename" title={doc.filename}>
            {doc.filename}
          </span>
        </div>
        <div className="chat-confirm-head-right">
          <button
            type="button"
            className="view-file-btn"
            onClick={() => onPreview(doc.id, doc.filename, rawDraft?.evidence ?? "")}
          >
            Preview
          </button>
          <span
            className={
              "chat-confirm-badge " +
              (isApproved
                ? "is-approved"
                : isRejected
                  ? "is-rejected"
                  : "is-pending")
            }
          >
            {isApproved ? (
              <>
                <CheckCircleIcon size={13} />
                <span>Saved to ledger</span>
              </>
            ) : isRejected ? (
              <span>Rejected</span>
            ) : isSaving ? (
              <span>Saving…</span>
            ) : (
              <span>Draft ready</span>
            )}
          </span>
        </div>
      </div>

      {!editing ? (
        <>
          <div className="chat-confirm-hero">
            <div className="chat-confirm-hero-left">
              <span className="chat-confirm-counterparty" title={cleanCounterpartyTitle}>
                {cleanCounterpartyTitle}
              </span>
              {showDescSubtitle && (
                <span className="chat-confirm-desc" title={cleanDescriptionSub}>
                  {cleanDescriptionSub}
                </span>
              )}
            </div>
            <div className="chat-confirm-hero-right">
              <span
                className={"chat-confirm-amt" + (values.direction === "income" ? " is-income" : "")}
              >
                {values.amount.trim()
                  ? money(
                      normalizeAmountInput(values.amount) ?? values.amount,
                      values.currency || currency,
                    )
                  : "Needs amount"}
              </span>
              {cardBaseHint && <span className="fx-base-pill">{cardBaseHint}</span>}
            </div>
          </div>

          <div className="chat-confirm-meta-strip" role="list" aria-label="Extracted draft summary">
            <div className="chat-confirm-meta-item" role="listitem">
              <span className="chat-confirm-meta-key">Category</span>
              <span className={"category-chip chat-confirm-cat-chip " + catMeta.tone}>
                <CategoryIcon icon={catMeta.icon} size={13} />
                <span>{catMeta.label}</span>
              </span>
            </div>

            <div className="chat-confirm-meta-item" role="listitem">
              <span className="chat-confirm-meta-key">Flow &amp; status</span>
              <span className="chat-confirm-flow-group">
                <span className="chat-confirm-dir-label">
                  {values.direction === "income" ? "Income" : "Expense"}
                </span>
                <span
                  className={"status-pill " + (values.status === "paid" ? "is-paid" : "is-open")}
                >
                  {values.status === "paid" ? "Paid" : "Open"}
                </span>
              </span>
            </div>

            <div className="chat-confirm-meta-item" role="listitem">
              <span className="chat-confirm-meta-key">Date</span>
              <span className="chat-confirm-date-val" title={dateVal || undefined}>
                {formatCardDate(dateVal)}
              </span>
            </div>
          </div>

          {isRecurring && (
            <div className="chat-confirm-recurring-banner">
              <span className="recurring-badge is-static">
                <SubscriptionNavIcon size={12} />
                <span>
                  Recurring ·{" "}
                  {formatCadenceLabelClient(
                    cadenceUnit,
                    cadenceInterval,
                    rawDraft?.billing_day,
                    rawDraft?.billing_month,
                  )}
                </span>
              </span>
              <span className="chat-confirm-recurring-hint">
                Also creates a subscription plan
              </span>
            </div>
          )}
        </>
      ) : (
        <div className="chat-confirm-edit-grid">
          <DraftFields
            form={form}
            compact
            fields={["counterparty", "amount", "currency", "direction", "status", "category"]}
            taxonomy={taxonomy}
            onOpenSettings={onOpenSettings}
            fieldOptions={{
              counterparty: { id: `confirm-counterparty-${doc.id}` },
              amount: { id: `confirm-amount-${doc.id}` },
              direction: { choices: DIRECTION_SELECT_OPTIONS },
              status: { choices: STATUS_SELECT_OPTIONS },
            }}
          />
          <div className="chat-confirm-input-label is-wide">
            <span>{values.status === "paid" ? "Paid date" : "Issued date"}</span>
            <DatePicker
              compact
              ariaLabel={values.status === "paid" ? "Paid date" : "Issued date"}
              value={dateVal}
              onChange={(next) => {
                setDateVal(next);
                setDateEdited(true);
                emitDraft(values, { dateVal: next, dateEdited: true });
              }}
            />
          </div>
          <DraftFields
            form={form}
            compact
            fields={["description"]}
            fieldOptions={{ description: { id: `confirm-description-${doc.id}` } }}
          />
          <div className="chat-confirm-recurring-edit is-wide">
            <label className="review-recurring-toggle">
              <input
                type="checkbox"
                checked={isRecurring}
                onChange={(event) => {
                  const checked = event.target.checked;
                  setIsRecurring(checked);
                  emitDraft(values, { isRecurring: checked });
                }}
              />
              <span className="review-recurring-title">
                <SubscriptionNavIcon size={14} />
                <span>Save as recurring subscription</span>
              </span>
            </label>
            {isRecurring && (
              <GlassSelect
                compact
                ariaLabel="Recurring cadence"
                value={`${cadenceUnit}:${cadenceInterval}`}
                options={CHAT_CADENCE_OPTIONS}
                onChange={(next) => {
                  const [u, iv] = next.split(":");
                  const nextUnit = (u as CadenceUnit) || "month";
                  const nextIv = Number(iv) || 1;
                  setCadenceUnit(nextUnit);
                  setCadenceInterval(nextIv);
                  emitDraft(values, {
                    isRecurring: true,
                    cadenceUnit: nextUnit,
                    cadenceInterval: nextIv,
                  });
                }}
              />
            )}
          </div>
        </div>
      )}

      {(form.error || confirmation.error) && (
        <p className="msg-error chat-confirm-error" role="alert">
          {form.error || confirmation.error}
        </p>
      )}

      {(isPending || isSaving) && (
        <div className="chat-confirm-actions">
          <button
            type="button"
            className="btn-confirm-save"
            disabled={busy || isSaving}
            onClick={handleConfirm}
          >
            {isSaving ? "Saving…" : "Confirm & Save"}
          </button>
          <button
            type="button"
            className="btn-confirm-edit"
            disabled={busy || isSaving}
            onClick={() => {
              setEditing((prev) => !prev);
              form.setError("");
            }}
          >
            {!editing && <EditPencilIcon size={13} />}
            <span>{editing ? "Done" : "Edit"}</span>
          </button>
          <button
            type="button"
            className="btn-confirm-reject"
            disabled={busy || isSaving}
            onClick={() => void onReject(msgId, doc.id)}
          >
            Reject
          </button>
        </div>
      )}

      {isApproved && (
        <div className="chat-confirm-saved-foot">
          <span className="chat-confirm-saved-copy">
            <CheckCircleIcon size={14} />
            <span>
              {confirmation.savedMonth && monthPattern.test(confirmation.savedMonth)
                ? `Saved to ${monthLabel(confirmation.savedMonth)}`
                : "Saved to ledger"}
            </span>
          </span>
          <button
            type="button"
            className="text-link-btn"
            onClick={() => onJumpToMonth(confirmation.savedMonth || activeMonth)}
          >
            {confirmation.savedMonth && confirmation.savedMonth !== activeMonth
              ? "View month"
              : "Open ledger"}
          </button>
        </div>
      )}
    </div>
  );
}

export function ChatActionCard({
  msgId,
  batch,
  currency,
  fxRates,
  budgetsLoaded,
  onApply,
  onCancel,
}: {
  msgId: string;
  batch: ChatActionBatchState;
  currency: string;
  fxRates?: Record<string, number>;
  budgetsLoaded: boolean;
  onApply: (msgId: string, actions: ProposedAction[], paidDateOverride?: string) => Promise<void>;
  onCancel: (msgId: string) => void;
}) {
  const firstAction = batch.actions[0];
  const meta = firstAction
    ? ACTION_TYPE_META[firstAction.action_type]
    : ACTION_TYPE_META.update_entry;
  const isMarkPaid = batch.actions.every((a) => a.action_type === "mark_paid");
  const [paidDate, setPaidDate] = useState(firstAction?.paid_on ?? todayIso());

  const isPending = batch.status === "pending";
  const isApplying = batch.status === "applying";
  const isApplied = batch.status === "applied";
  const isCancelled = batch.status === "cancelled";
  const budgetsBlocked = budgetsBlockBatch(budgetsLoaded, batch.actions);

  const confirmText = isApplying
    ? "Applying…"
    : batch.actions.length > 1
      ? `Confirm all (${batch.actions.length})`
      : meta.confirmLabel;

  return (
    <div
      className={
        "chat-action-card " +
        meta.toneClass +
        (isApplied ? " is-applied" : isCancelled ? " is-cancelled" : "")
      }
      role="region"
      aria-label={firstAction?.label ?? "Confirm ledger action"}
    >
      <div className="chat-action-head">
        <span className={"chat-action-type-pill " + meta.toneClass}>{meta.pill}</span>
        <span
          className={
            "chat-confirm-badge " +
            (isApplied ? "is-approved" : isCancelled ? "is-rejected" : "is-pending")
          }
        >
          {isApplied ? (
            <>
              <CheckCircleIcon size={13} />
              <span>Applied</span>
            </>
          ) : isCancelled ? (
            <span>Cancelled</span>
          ) : isApplying ? (
            <span>Applying…</span>
          ) : (
            <span>Confirm action</span>
          )}
        </span>
      </div>

      <div className="chat-action-items">
        {batch.actions.map((act, idx) => {
          const itemAmt = act.action_type === "set_budget" ? act.monthly_limit : act.amount;
          const itemCurr = act.currency ?? currency;
          const baseHint = itemAmt
            ? convertedBaseHint(
                { amount: itemAmt, currency: itemCurr, base_amount: act.base_amount },
                currency,
                fxRates,
              )
            : null;
          const primaryName =
            act.action_type === "set_budget"
              ? `${(act.category ?? "Category").replace(/^\w/, (c) => c.toUpperCase())} budget`
              : act.counterparty || act.description || act.label;

          return (
            <div className="chat-action-item" key={(act.entry_id ?? act.category ?? "act") + idx}>
              <div className="chat-action-item-left">
                <span className="chat-action-item-title">{primaryName}</span>
                {act.change_summary && (
                  <span className="chat-action-item-change">
                    {isMarkPaid && isPending && paidDate
                      ? `Status: Open → Paid (${formatCardDate(paidDate)})`
                      : act.change_summary.replaceAll("->", "→")}
                  </span>
                )}
              </div>
              {itemAmt && (
                <div className="chat-action-item-amt">
                  <span className="chat-action-amt-main">{money(itemAmt, itemCurr)}</span>
                  {baseHint && <span className="fx-base-pill">{baseHint}</span>}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {isMarkPaid && (isPending || isApplying) && (
        <div className="chat-action-date-row">
          <span className="chat-action-date-label">Paid date</span>
          <DatePicker
            compact
            ariaLabel="Paid date"
            value={paidDate}
            disabled={isApplying}
            onChange={setPaidDate}
          />
        </div>
      )}

      {batch.error && (
        <p className="msg-error chat-confirm-error" role="alert">
          {batch.error}
        </p>
      )}

      {(isPending || isApplying) && (
        <div className="chat-confirm-actions">
          <button
            type="button"
            className={
              firstAction?.action_type === "delete_entry"
                ? "btn-confirm-save is-danger"
                : "btn-confirm-save"
            }
            disabled={isApplying || budgetsBlocked !== null}
            title={budgetsBlocked ?? undefined}
            onClick={() =>
              void onApply(msgId, batch.actions, isMarkPaid ? paidDate || todayIso() : undefined)
            }
          >
            {confirmText}
          </button>
          <button
            type="button"
            className="btn-confirm-reject"
            disabled={isApplying}
            onClick={() => onCancel(msgId)}
          >
            Cancel
          </button>
        </div>
      )}
    </div>
  );
}

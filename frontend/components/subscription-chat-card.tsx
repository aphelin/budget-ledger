"use client";

import { useId } from "react";

import { CategoryIcon, getCategoryMeta, type CategoryMainItem } from "@/lib/categories";
import { convertAmountClientStrict } from "./fx-converter";
import {
  computeAnnualEquivalentNumber,
  computeMonthlyEquivalentNumber,
  formatCadenceLabelClient,
  formatLongIsoDate,
  formatRateSuffix,
  formatScheduleSummaryClient,
  money,
  normalizeAmountInput,
  type ProposedAction,
  type SubscriptionListResponse,
} from "@/lib/ledger";
import { budgetsBlockBatch } from "./dashboard/helpers";
import { CheckCircleIcon, SubscriptionNavIcon } from "./nav-icons";

export type SubscriptionActionBatch = {
  actions: ProposedAction[];
  status: "pending" | "applying" | "applied" | "cancelled";
  error?: string;
};

type SubActionTone = "create" | "update" | "pause" | "danger";

const SUB_ACTION_META: Record<
  string,
  {
    pill: string;
    confirmLabel: string;
    appliedLabel: string;
    tone: SubActionTone;
  }
> = {
  create_subscription: {
    pill: "New subscription",
    confirmLabel: "Confirm subscription",
    appliedLabel: "Subscription active",
    tone: "create",
  },
  resume_subscription: {
    pill: "Resume plan",
    confirmLabel: "Confirm & resume",
    appliedLabel: "Plan resumed",
    tone: "create",
  },
  update_subscription: {
    pill: "Update plan",
    confirmLabel: "Confirm update",
    appliedLabel: "Plan updated",
    tone: "update",
  },
  pause_subscription: {
    pill: "Pause plan",
    confirmLabel: "Confirm & pause",
    appliedLabel: "Plan paused",
    tone: "pause",
  },
  cancel_subscription: {
    pill: "Cancel plan",
    confirmLabel: "Confirm cancellation",
    appliedLabel: "Plan cancelled",
    tone: "danger",
  },
  delete_subscription: {
    pill: "Delete plan",
    confirmLabel: "Confirm delete",
    appliedLabel: "Plan removed",
    tone: "danger",
  },
};

function ArrowRightIcon({ size = 13 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <path
        d="M3.25 8h9.5M9.25 4.5 12.75 8l-3.5 3.5"
        stroke="currentColor"
        strokeWidth="1.65"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function resolveActionBaseAmount(
  act: ProposedAction,
  baseCurrency: string,
  fxRates?: Record<string, number>,
): number | null {
  if (act.base_amount && Number.isFinite(Number(act.base_amount))) {
    const parsed = Number(act.base_amount);
    if (parsed > 0) return parsed;
  }
  const normalized = act.amount ? normalizeAmountInput(act.amount) : null;
  const rawNum = normalized ? Number(normalized) : Number.NaN;
  if (!Number.isFinite(rawNum) || rawNum <= 0) return null;

  const fromCurr = (act.currency?.trim() || baseCurrency || "USD").toUpperCase();
  const baseCurr = (baseCurrency.trim() || "USD").toUpperCase();
  if (fromCurr === baseCurr) return rawNum;
  return convertAmountClientStrict(rawNum, fromCurr, baseCurr, fxRates);
}

function resolveActionMonthlyEq(
  act: ProposedAction,
  baseCurrency: string,
  fxRates?: Record<string, number>,
): number | null {
  if (act.monthly_equivalent && Number.isFinite(Number(act.monthly_equivalent))) {
    const parsed = Number(act.monthly_equivalent);
    if (parsed > 0) return parsed;
  }
  const baseVal = resolveActionBaseAmount(act, baseCurrency, fxRates);
  if (baseVal === null) return null;

  const unit = act.cadence_unit ?? "month";
  const interval = act.cadence_interval ?? 1;
  return computeMonthlyEquivalentNumber(baseVal, unit, interval);
}

function resolveActionAnnualEq(
  act: ProposedAction,
  baseCurrency: string,
  fxRates?: Record<string, number>,
  fallbackMonthlyEq?: number | null,
): number | null {
  const baseVal = resolveActionBaseAmount(act, baseCurrency, fxRates);
  if (baseVal !== null) {
    const unit = act.cadence_unit ?? "month";
    const interval = act.cadence_interval ?? 1;
    return computeAnnualEquivalentNumber(baseVal, unit, interval);
  }
  if (fallbackMonthlyEq !== null && fallbackMonthlyEq !== undefined && fallbackMonthlyEq > 0) {
    return fallbackMonthlyEq * 12;
  }
  return null;
}

function resolveActionBaseHint(
  act: ProposedAction,
  baseCurrency: string,
  fxRates?: Record<string, number>,
): string | null {
  const fromCurr = act.currency?.trim().toUpperCase() ?? "";
  const baseCurr = baseCurrency.trim().toUpperCase();
  if (!fromCurr || !baseCurr || fromCurr === baseCurr) return null;
  if (act.base_amount && Number.isFinite(Number(act.base_amount))) {
    return `≈ ${money(act.base_amount, baseCurr)}`;
  }
  const normalized = act.amount ? normalizeAmountInput(act.amount) : null;
  const rawNum = normalized ? Number(normalized) : Number.NaN;
  if (!Number.isFinite(rawNum) || rawNum <= 0) return null;
  const converted = convertAmountClientStrict(rawNum, fromCurr, baseCurr, fxRates);
  if (converted === null) return null;
  return `≈ ${money(converted.toFixed(2), baseCurr)}`;
}

function buildTransformation(
  act: ProposedAction,
  cadenceLabel: string,
  itemCurr: string,
): { before: string; after: string } | null {
  if (act.action_type === "pause_subscription") {
    return { before: "Active", after: "Paused" };
  }
  if (act.action_type === "resume_subscription") {
    return { before: "Paused", after: "Active" };
  }
  if (act.action_type === "cancel_subscription") {
    return { before: "Active", after: "Cancelled" };
  }
  if (act.action_type === "delete_subscription") {
    return { before: "Active", after: "Removed" };
  }
  if (act.action_type === "update_subscription") {
    const prevCad = act.previous_cadence_label?.trim() || null;
    const prevAmt = act.previous_amount ? money(act.previous_amount, itemCurr) : null;
    const nextAmt = act.amount ? money(act.amount, itemCurr) : null;

    if (prevCad && prevAmt && nextAmt && (prevCad !== cadenceLabel || prevAmt !== nextAmt)) {
      return {
        before: `${prevCad} · ${prevAmt}`,
        after: `${cadenceLabel} · ${nextAmt}`,
      };
    }
    if (prevCad && prevCad !== cadenceLabel) {
      return { before: prevCad, after: cadenceLabel };
    }
    if (prevAmt && nextAmt && prevAmt !== nextAmt) {
      return { before: prevAmt, after: nextAmt };
    }
    if (act.change_summary) {
      const normalized = act.change_summary.replaceAll("->", "→");
      const parts = normalized.split("→").map((p) => p.trim());
      if (parts.length === 2 && parts[0] && parts[1]) {
        return { before: parts[0], after: parts[1] };
      }
    }
  }
  return null;
}

export type SubscriptionActionCardProps = {
  msgId: string;
  batch: SubscriptionActionBatch;
  currency: string;
  fxRates?: Record<string, number>;
  taxonomy?: readonly CategoryMainItem[];
  budgetsLoaded: boolean;
  onApply: (msgId: string, actions: ProposedAction[]) => Promise<void>;
  onCancel: (msgId: string) => void;
  onOpenSubscriptions?: () => void;
};

export function SubscriptionActionCard({
  msgId,
  batch,
  currency,
  fxRates,
  taxonomy,
  budgetsLoaded,
  onApply,
  onCancel,
  onOpenSubscriptions,
}: SubscriptionActionCardProps) {
  const rawPatternId = useId();
  const stripeId = "sub-card-hatch-" + rawPatternId.replace(/[^a-zA-Z0-9_-]/g, "");

  const firstAction = batch.actions[0];
  const meta =
    (firstAction ? SUB_ACTION_META[firstAction.action_type] : null) ??
    SUB_ACTION_META.update_subscription;

  const isPending = batch.status === "pending";
  const isApplying = batch.status === "applying";
  const isApplied = batch.status === "applied";
  const isCancelled = batch.status === "cancelled";
  const budgetsBlocked = budgetsBlockBatch(budgetsLoaded, batch.actions);

  const firstCadencePill = firstAction
    ? firstAction.cadence_label ||
      (firstAction.cadence_unit
        ? formatCadenceLabelClient(
            firstAction.cadence_unit,
            firstAction.cadence_interval ?? 1,
            firstAction.billing_day,
            firstAction.billing_month,
          )
        : null)
    : null;

  const confirmText = isApplying
    ? "Applying…"
    : batch.actions.length > 1
      ? `Confirm all (${batch.actions.length})`
      : meta.confirmLabel;

  return (
    <div
      className={
        `sub-chat-card is-tone-${meta.tone}` +
        (isApplied ? " is-applied" : isCancelled ? " is-cancelled" : "")
      }
      role="region"
      aria-label={firstAction?.label ?? "Confirm subscription change"}
    >
      {/* Sculpted Cycle Header Band with delicate diagonal micro-pinstripe */}
      <div className="sub-chat-head">
        <svg className="sub-chat-head-pattern" aria-hidden="true" width="100%" height="100%">
          <defs>
            <pattern
              id={stripeId}
              width="7"
              height="7"
              patternTransform="rotate(38 0 0)"
              patternUnits="userSpaceOnUse"
            >
              <line x1="0" y1="0" x2="0" y2="7" stroke="currentColor" strokeWidth="1" />
            </pattern>
          </defs>
          <rect width="100%" height="100%" fill={`url(#${stripeId})`} />
        </svg>

        <div className="sub-chat-head-left">
          <span className={`sub-orbit-badge is-tone-${meta.tone}`} aria-hidden="true">
            <SubscriptionNavIcon size={15} />
          </span>
          <div className="sub-chat-head-pills">
            <span className={`sub-chat-action-pill is-tone-${meta.tone}`}>{meta.pill}</span>
            {firstCadencePill && batch.actions.length === 1 && (
              <span className="sub-chat-cadence-pill">{firstCadencePill}</span>
            )}
          </div>
        </div>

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
            <span>Confirm plan</span>
          )}
        </span>
      </div>

      {/* Action Items (Flat hairline separation, zero nested cards) */}
      <div className="sub-chat-body">
        {batch.actions.map((act, idx) => {
          const itemCurr = (act.currency ?? currency).trim().toUpperCase() || currency;
          const cadenceLabel =
            act.cadence_label ||
            (act.cadence_unit
              ? formatCadenceLabelClient(
                  act.cadence_unit,
                  act.cadence_interval ?? 1,
                  act.billing_day,
                  act.billing_month,
                )
              : "Monthly");
          const scheduleText =
            act.schedule_summary ||
            (act.cadence_unit
              ? formatScheduleSummaryClient(
                  act.cadence_unit,
                  act.cadence_interval ?? 1,
                  act.billing_day,
                  act.billing_month,
                )
              : null);
          const rateSuffix = formatRateSuffix(act.cadence_unit, act.cadence_interval);
          const baseHint = resolveActionBaseHint(act, currency, fxRates);
          const monthlyEqNum = resolveActionMonthlyEq(act, currency, fxRates);
          const annualEqNum = resolveActionAnnualEq(act, currency, fxRates, monthlyEqNum);
          const transform = buildTransformation(act, cadenceLabel, itemCurr);
          const catMeta = act.category
            ? getCategoryMeta(act.category, act.direction ?? "expense", taxonomy)
            : null;

          const nextChargeText =
            act.action_type === "cancel_subscription" || act.action_type === "delete_subscription"
              ? "Stops auto-billing"
              : act.action_type === "pause_subscription"
                ? "Held until resumed"
                : act.next_charge_on
                  ? formatLongIsoDate(act.next_charge_on)
                  : act.start_on
                    ? formatLongIsoDate(act.start_on)
                    : "Scheduled";

          const annualImpactLabel =
            annualEqNum !== null && annualEqNum > 0
              ? act.action_type === "cancel_subscription" ||
                act.action_type === "delete_subscription"
                ? `−${money(annualEqNum.toFixed(2), currency)}/yr freed`
                : act.action_type === "pause_subscription"
                  ? `${money(annualEqNum.toFixed(2), currency)}/yr held`
                  : `${money(annualEqNum.toFixed(2), currency)}/yr recurring`
              : null;

          return (
            <div
              className="sub-chat-entry"
              key={(act.subscription_id ?? act.counterparty ?? "sub") + idx}
            >
              <div className="sub-chat-hero">
                <div className="sub-chat-hero-left">
                  <div className="sub-chat-vendor-line">
                    <span className="sub-chat-vendor">
                      {act.counterparty || act.description || act.label}
                    </span>
                    {catMeta && (
                      <span className={"category-chip sub-chat-cat-chip " + catMeta.tone}>
                        <CategoryIcon icon={catMeta.icon} size={11} />
                        <span>{catMeta.label}</span>
                      </span>
                    )}
                  </div>
                  {scheduleText && <span className="sub-chat-schedule">{scheduleText}</span>}
                </div>

                {act.amount && (
                  <div className="sub-chat-hero-right">
                    <span className="sub-chat-rate">
                      {money(act.amount, itemCurr)}
                      <span className="sub-chat-rate-unit">{rateSuffix}</span>
                    </span>
                    {baseHint && <span className="fx-base-pill">{baseHint}</span>}
                  </div>
                )}
              </div>

              {(transform || annualImpactLabel) && (
                <div className="sub-chat-impact-row">
                  {transform && (
                    <div className="sub-chat-transform" aria-label="Before and after change">
                      <span className="sub-transform-before">{transform.before}</span>
                      <span className="sub-transform-arrow" aria-hidden="true">
                        <ArrowRightIcon size={12} />
                      </span>
                      <span className={`sub-transform-after is-tone-${meta.tone}`}>
                        {transform.after}
                      </span>
                    </div>
                  )}
                  {annualImpactLabel && (
                    <span className={`sub-chat-annual-pill is-tone-${meta.tone}`}>
                      {annualImpactLabel}
                    </span>
                  )}
                </div>
              )}

              {/* Signature Dashed Billing-Stub Cycle Strip */}
              <div className="sub-chat-cycle-strip" role="list" aria-label="Billing cycle details">
                <div className="sub-cycle-col" role="listitem">
                  <span className="sub-cycle-key">Cadence</span>
                  <span className="sub-cycle-val">
                    {act.previous_cadence_label &&
                    act.previous_cadence_label !== cadenceLabel &&
                    act.action_type === "update_subscription" ? (
                      <>
                        <span className="sub-cycle-prev">{act.previous_cadence_label}</span>
                        {" → "}
                        <span className="sub-cycle-next">{cadenceLabel}</span>
                      </>
                    ) : (
                      cadenceLabel
                    )}
                  </span>
                </div>

                <div className="sub-cycle-col" role="listitem">
                  <span className="sub-cycle-key">Next charge</span>
                  <span className="sub-cycle-val">{nextChargeText}</span>
                </div>

                <div className="sub-cycle-col is-mono" role="listitem">
                  <span className="sub-cycle-key">Monthly eq.</span>
                  <span className="sub-cycle-val is-mono">
                    {monthlyEqNum !== null ? `${money(monthlyEqNum.toFixed(2), currency)}/mo` : "—"}
                  </span>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {batch.error && (
        <p className="msg-error sub-chat-error" role="alert">
          {batch.error}
        </p>
      )}

      {(isPending || isApplying) && (
        <div className="sub-chat-footer">
          <button
            type="button"
            className={
              meta.tone === "danger"
                ? "sub-chat-confirm-btn is-danger"
                : meta.tone === "update" || meta.tone === "pause"
                  ? "sub-chat-confirm-btn is-ochre"
                  : "sub-chat-confirm-btn is-moss"
            }
            disabled={isApplying || budgetsBlocked !== null}
            title={budgetsBlocked ?? undefined}
            onClick={() => void onApply(msgId, batch.actions)}
          >
            {confirmText}
          </button>
          <button
            type="button"
            className="sub-chat-cancel-btn"
            disabled={isApplying}
            onClick={() => onCancel(msgId)}
          >
            Cancel
          </button>
        </div>
      )}

      {isApplied && (
        <div className="sub-chat-applied-foot">
          <span className="sub-chat-applied-copy">
            <CheckCircleIcon size={14} />
            <span>{meta.appliedLabel}</span>
          </span>
          {onOpenSubscriptions && (
            <button
              type="button"
              className="sub-chat-link-btn"
              onClick={onOpenSubscriptions}
            >
              <span>Open Subscriptions</span>
              <ArrowRightIcon size={13} />
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export type SubscriptionSummaryChatCardProps = {
  overview: SubscriptionListResponse;
  currency?: string;
  onOpenSubscriptions?: () => void;
};

export function SubscriptionSummaryChatCard({
  overview,
  currency,
  onOpenSubscriptions,
}: SubscriptionSummaryChatCardProps) {
  const rawPatternId = useId();
  const stripeId = "sub-summary-hatch-" + rawPatternId.replace(/[^a-zA-Z0-9_-]/g, "");

  const summary = overview.summary;
  const displayCurr = summary.currency || currency || "USD";
  const allSubs = overview.subscriptions ?? [];

  const sortedSubs = [...allSubs].sort((a, b) => {
    const order = { active: 0, paused: 1, cancelled: 2 };
    if (order[a.status] !== order[b.status]) return order[a.status] - order[b.status];
    return a.next_charge_on.localeCompare(b.next_charge_on);
  });
  const previewSubs = sortedSubs.slice(0, 6);
  const remainingCount = Math.max(0, sortedSubs.length - previewSubs.length);

  return (
    <div
      className="sub-chat-card is-summary-card is-tone-create"
      role="region"
      aria-label="Recurring subscriptions overview"
    >
      <div className="sub-chat-head">
        <svg className="sub-chat-head-pattern" aria-hidden="true" width="100%" height="100%">
          <defs>
            <pattern
              id={stripeId}
              width="7"
              height="7"
              patternTransform="rotate(38 0 0)"
              patternUnits="userSpaceOnUse"
            >
              <line x1="0" y1="0" x2="0" y2="7" stroke="currentColor" strokeWidth="1" />
            </pattern>
          </defs>
          <rect width="100%" height="100%" fill={`url(#${stripeId})`} />
        </svg>

        <div className="sub-chat-head-left">
          <span className="sub-orbit-badge is-tone-create" aria-hidden="true">
            <SubscriptionNavIcon size={15} />
          </span>
          <div className="sub-chat-head-pills">
            <span className="sub-chat-action-pill is-tone-create">Recurring plans</span>
            <span className="sub-chat-cadence-pill">
              {summary.active_count} active
              {summary.paused_count > 0 ? ` · ${summary.paused_count} paused` : ""}
            </span>
          </div>
        </div>
      </div>

      <div className="sub-chat-cycle-strip is-summary-strip" role="list" aria-label="Recurring run rate">
        <div className="sub-cycle-col" role="listitem">
          <span className="sub-cycle-key">Monthly rate</span>
          <span className="sub-cycle-val is-mono">
            {money(summary.monthly_recurring_expenses, displayCurr)}
          </span>
        </div>
        <div className="sub-cycle-col" role="listitem">
          <span className="sub-cycle-key">Annualized</span>
          <span className="sub-cycle-val is-mono">
            {money(summary.annual_recurring_expenses, displayCurr)}
          </span>
        </div>
        <div className="sub-cycle-col" role="listitem">
          <span className="sub-cycle-key">Next 30 days</span>
          <span className="sub-cycle-val is-mono">
            {money(summary.upcoming_30d_total, displayCurr)}
          </span>
        </div>
      </div>

      {previewSubs.length > 0 ? (
        <ul className="sub-summary-list" aria-label="Subscriptions list">
          {previewSubs.map((sub) => (
            <li
              className={"sub-summary-row" + (sub.status !== "active" ? ` is-${sub.status}` : "")}
              key={sub.id}
            >
              <div className="sub-summary-row-left">
                <span className="sub-summary-vendor">{sub.counterparty}</span>
                <span className="sub-summary-meta">
                  <span>{sub.cadence_label}</span>
                  <span aria-hidden="true">·</span>
                  <span>
                    {sub.status === "active"
                      ? `Next ${formatLongIsoDate(sub.next_charge_on)}`
                      : sub.status === "paused"
                        ? "Paused"
                        : "Cancelled"}
                  </span>
                </span>
              </div>
              <div className="sub-summary-row-right">
                <span className="sub-summary-amt">
                  {money(sub.amount, sub.currency)}
                  <span className="sub-chat-rate-unit">
                    {formatRateSuffix(sub.cadence_unit, sub.cadence_interval)}
                  </span>
                </span>
                {sub.currency.toUpperCase() !== displayCurr.toUpperCase() && (
                  <span className="sub-summary-eq">
                    {money(sub.monthly_equivalent, displayCurr)}/mo
                  </span>
                )}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="sub-summary-empty">
          No recurring plans saved yet. Ask Copilot to add one or open Subscriptions.
        </p>
      )}

      {(remainingCount > 0 || onOpenSubscriptions) && (
        <div className="sub-chat-applied-foot">
          <span className="sub-summary-more">
            {remainingCount > 0
              ? `+${remainingCount} more ${remainingCount === 1 ? "plan" : "plans"}`
              : summary.upcoming_count > 0
                ? `${summary.upcoming_count} due in next 30 days`
                : "Auto-billed on cycle date"}
          </span>
          {onOpenSubscriptions && (
            <button
              type="button"
              className="sub-chat-link-btn"
              onClick={onOpenSubscriptions}
            >
              <span>Manage in Subscriptions</span>
              <ArrowRightIcon size={13} />
            </button>
          )}
        </div>
      )}
    </div>
  );
}

"use client";

import {
  CategoryIcon,
  getCategoryMeta,
  type CategoryMainItem,
} from "@/lib/categories";
import {
  computeAnnualEquivalentNumber,
  formatLongIsoDate,
  formatRateSuffix,
  formatRenewalCountdown,
  money,
  type Subscription,
  type SubscriptionStatus,
} from "@/lib/ledger";
import { EditPencilIcon, SubscriptionNavIcon } from "../nav-icons";

export type SubscriptionPlanRowProps = {
  sub: Subscription;
  displayCurrency: string;
  taxonomy?: readonly CategoryMainItem[];
  isRowBusy: boolean;
  anyRowBusy: boolean;
  isDeletingThis: boolean;
  onEdit: (sub: Subscription) => void;
  onStatusTransition: (sub: Subscription, nextStatus: SubscriptionStatus) => void;
  onRequestDelete: (subId: string) => void;
  onCancelDelete: () => void;
  onConfirmDelete: (sub: Subscription) => void;
};

export function SubscriptionPlanRow({
  sub,
  displayCurrency,
  taxonomy,
  isRowBusy,
  anyRowBusy,
  isDeletingThis,
  onEdit,
  onStatusTransition,
  onRequestDelete,
  onCancelDelete,
  onConfirmDelete,
}: SubscriptionPlanRowProps) {
  const catMeta = getCategoryMeta(sub.category, sub.direction, taxonomy);
  const countdown = formatRenewalCountdown(sub.next_charge_on, sub.status);
  const rateSuffix = formatRateSuffix(sub.cadence_unit, sub.cadence_interval);
  const baseAmtNum = Number(sub.base_amount);
  const annualNum =
    Number.isFinite(baseAmtNum) && baseAmtNum > 0
      ? computeAnnualEquivalentNumber(baseAmtNum, sub.cadence_unit, sub.cadence_interval)
      : Number(sub.monthly_equivalent) * 12;
  const isForeign =
    sub.currency.trim().toUpperCase() !== displayCurrency.trim().toUpperCase();

  return (
    <li className={"sub-row" + (sub.status !== "active" ? ` is-${sub.status}` : "")}>
      <div className="sub-row-main">
        <span className={"cat-avatar sub-row-avatar " + catMeta.tone} aria-hidden="true">
          <CategoryIcon icon={catMeta.icon} size={18} />
        </span>

        <div className="sub-row-copy">
          <div className="sub-row-title-line">
            <span className="sub-row-vendor">{sub.counterparty}</span>
            <span className={`sub-status-pill is-${sub.status}`}>
              {sub.status === "active"
                ? "Active"
                : sub.status === "paused"
                  ? "Paused"
                  : "Cancelled"}
            </span>
            {sub.direction === "income" && (
              <span className="sub-dir-pill is-income">Income</span>
            )}
          </div>

          <p className="sub-row-schedule">{sub.schedule_summary}</p>

          <div className="sub-row-meta">
            <span className={"category-chip " + catMeta.tone}>{catMeta.label}</span>
            <span className="sub-cadence-chip">
              <SubscriptionNavIcon size={12} />
              <span>{sub.cadence_label}</span>
            </span>
            {sub.charge_count > 0 && (
              <span className="sub-cycles-billed">
                {sub.charge_count} {sub.charge_count === 1 ? "cycle" : "cycles"} billed
              </span>
            )}
          </div>
        </div>
      </div>

      <div className="sub-row-renewal">
        <span className={`sub-countdown-pill is-${countdown.tone}`}>
          {countdown.label}
        </span>
        <span className="sub-next-date">
          {sub.status === "active"
            ? formatLongIsoDate(sub.next_charge_on)
            : sub.last_charged_on
              ? `Last ${formatLongIsoDate(sub.last_charged_on)}`
              : "No charges yet"}
        </span>
      </div>

      <div className="sub-row-amount">
        <span
          className={
            "sub-amount-native" + (sub.direction === "income" ? " is-income" : "")
          }
        >
          {money(sub.amount, sub.currency)}
          <span className="sub-amount-unit">{rateSuffix}</span>
        </span>
        <div className="sub-amount-sub">
          {isForeign && (
            <span className="fx-base-pill">
              ≈ {money(sub.base_amount, displayCurrency)}
            </span>
          )}
          <span className="sub-amount-eq">
            {money(sub.monthly_equivalent, displayCurrency)}/mo
            {Number.isFinite(annualNum) && annualNum > 0
              ? ` · ${money(annualNum.toFixed(2), displayCurrency)}/yr`
              : ""}
          </span>
        </div>
      </div>

      <div className="sub-row-actions">
        {isDeletingThis ? (
          <div className="sub-inline-delete" role="alert">
            <button
              type="button"
              className="sub-act-btn is-danger"
              disabled={anyRowBusy}
              onClick={() => onConfirmDelete(sub)}
            >
              {isRowBusy ? "Deleting…" : "Confirm delete"}
            </button>
            <button
              type="button"
              className="sub-act-btn"
              disabled={anyRowBusy}
              onClick={onCancelDelete}
            >
              Keep
            </button>
          </div>
        ) : (
          <>
            <button
              type="button"
              className="sub-act-btn"
              disabled={anyRowBusy}
              onClick={() => onEdit(sub)}
            >
              <EditPencilIcon size={13} />
              <span>Edit</span>
            </button>

            {sub.status === "active" ? (
              <button
                type="button"
                className="sub-act-btn is-pause"
                disabled={anyRowBusy}
                onClick={() => onStatusTransition(sub, "paused")}
              >
                {isRowBusy ? "Saving…" : "Pause"}
              </button>
            ) : (
              <button
                type="button"
                className="sub-act-btn is-resume"
                disabled={anyRowBusy}
                onClick={() => onStatusTransition(sub, "active")}
              >
                {isRowBusy ? "Saving…" : "Resume"}
              </button>
            )}

            {sub.status !== "cancelled" && (
              <button
                type="button"
                className="sub-act-btn is-cancel"
                disabled={anyRowBusy}
                onClick={() => onStatusTransition(sub, "cancelled")}
              >
                Cancel
              </button>
            )}

            <button
              type="button"
              className="sub-act-btn is-delete-ghost"
              aria-label={`Delete ${sub.counterparty}`}
              disabled={anyRowBusy}
              onClick={() => onRequestDelete(sub.id)}
            >
              Delete
            </button>
          </>
        )}
      </div>
    </li>
  );
}

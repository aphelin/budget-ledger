"use client";

import Image from "next/image";
import { AnalyticsChart } from "../analytics-chart";
import { CategoryIcon, getCategoryMeta, type CategoryMainItem } from "@/lib/categories";
import {
  formatCents,
  money,
  netCash,
  originalUrl,
  shortDate,
  totalUnpaid,
  type AuthUser,
  type LedgerEntry,
  type Overview,
  type WorkspaceMeta,
} from "@/lib/ledger";
import { SubscriptionNavIcon } from "../nav-icons";
import { convertedBaseHint, isPaidInPeriod } from "./helpers";
import {
  OpticalMoney,
  SkeletonAnalytics,
  SkeletonEntriesTable,
  SkeletonKpiDeck,
} from "./primitives";
import type {
  EntryFilter,
  InspectorOpenOptions,
  KpiStats,
  WorkspaceView,
} from "./types";
import { UploadCard, type UploadCardProps } from "./upload-card";

type NetCashValue = ReturnType<typeof netCash>;
type UnpaidValue = ReturnType<typeof totalUnpaid>;

export type OverviewViewProps = {
  authUser: AuthUser | null;
  meta: WorkspaceMeta | null;
  currentOverview: Overview | null;
  overviewError: string;
  net: NetCashValue | null;
  unpaid: UnpaidValue | null;
  kpiStats: KpiStats | null;
  activeCurrency: string;
  fxRates?: Record<string, number>;
  activeStartDate: string;
  activeEndDate: string;
  activePeriodLabel: string;
  month: string;
  taxonomy: readonly CategoryMainItem[];
  categoryFilter: string | null;
  onSelectCategory: (next: string | null) => void;
  analyticsCollapsed: boolean;
  onToggleAnalyticsCollapse: () => void;
  recentEntries: LedgerEntry[];
  entryActionError: string;
  markingPaidId: string | null;
  onQuickMarkPaid: (entry: LedgerEntry) => void;
  onOpenInspector: (documentId: string, opts?: InspectorOpenOptions) => void;
  onNavigate: (view: WorkspaceView) => void;
  onFilterTransactions: (filter: EntryFilter) => void;
  onTriggerQuickUpload: () => void;
  onOpenManualDrawer: () => void;
  uploadCardProps: Omit<UploadCardProps, "collapsible">;
};

export function OverviewView({
  authUser,
  meta,
  currentOverview,
  overviewError,
  net,
  unpaid,
  kpiStats,
  activeCurrency,
  fxRates,
  activeStartDate,
  activeEndDate,
  activePeriodLabel,
  month,
  taxonomy,
  categoryFilter,
  onSelectCategory,
  analyticsCollapsed,
  onToggleAnalyticsCollapse,
  recentEntries,
  entryActionError,
  markingPaidId,
  onQuickMarkPaid,
  onOpenInspector,
  onNavigate,
  onFilterTransactions,
  onTriggerQuickUpload,
  onOpenManualDrawer,
  uploadCardProps,
}: OverviewViewProps) {
  return (
    <>
      {authUser &&
        !authUser.is_guest &&
        meta !== null &&
        meta.total_documents === 0 &&
        currentOverview !== null &&
        currentOverview.entries.length === 0 && (
          <section
            className="card empty-onboarding-strip"
            aria-label="Get started with your private ledger"
          >
            <Image
              src="/landing-moss-hero.webp"
              alt=""
              aria-hidden="true"
              width={1600}
              height={900}
              unoptimized
              loading="lazy"
              className="empty-onboarding-art is-dark-art"
            />
            <Image
              src="/landing-moss-light.webp"
              alt=""
              aria-hidden="true"
              width={1600}
              height={900}
              unoptimized
              loading="lazy"
              className="empty-onboarding-art is-light-art"
            />
            <div className="empty-onboarding-copy">
              <h2>
                Welcome, {authUser.name.split(/\s+/)[0] || "there"}. Your private ledger is ready.
              </h2>
              <p>
                Upload receipts in USD, EUR, GBP, GEL, or 30 other currencies. Budget Ledger reads
                each file into a draft and converts the total to {activeCurrency}.
              </p>
            </div>
            <div className="empty-onboarding-actions">
              <button type="button" className="btn btn-brand" onClick={onTriggerQuickUpload}>
                + Upload first receipt
              </button>
              <button type="button" className="btn btn-secondary" onClick={onOpenManualDrawer}>
                + Add manual entry
              </button>
            </div>
          </section>
        )}

      {/* Band 1: Executive 4-Card KPI Deck */}
      <section className="kpi-deck" id="overview" aria-label="Period summary metrics">
        {currentOverview && net && unpaid && kpiStats ? (
          <>
            <div className="kpi-card is-hero">
              <div className="kpi-card-top">
                <span className="kpi-label">Net cash flow</span>
                <span
                  className={
                    "hero-status-pill " +
                    (net.sign === "positive"
                      ? "is-pos"
                      : net.sign === "negative"
                        ? "is-neg"
                        : "is-flat")
                  }
                >
                  {kpiStats.savingsRate !== null && net.sign === "positive"
                    ? `+${kpiStats.savingsRate}% saved`
                    : net.sign === "negative"
                      ? "Net outflow"
                      : "Balanced"}
                </span>
              </div>
              <div className="kpi-hero-figure">
                {net.sign === "negative" && <span aria-hidden="true">−</span>}
                <span>
                  <OpticalMoney value={net.absFormatted} />
                </span>
              </div>
              <div className="hero-flow-track" aria-hidden="true">
                <svg
                  className="hero-flow-stripes"
                  width="100%"
                  height="100%"
                  preserveAspectRatio="none"
                >
                  <defs>
                    <pattern
                      id="hero-track-hatch"
                      width="6"
                      height="6"
                      patternTransform="rotate(45 0 0)"
                      patternUnits="userSpaceOnUse"
                    >
                      <line
                        x1="0"
                        y1="0"
                        x2="0"
                        y2="6"
                        stroke="rgba(244, 245, 240, 0.24)"
                        strokeWidth="1.8"
                      />
                    </pattern>
                  </defs>
                  <rect width="100%" height="100%" fill="url(#hero-track-hatch)" />
                </svg>
                {kpiStats.flowTotal > 0 ? (
                  <div className="hero-flow-bars">
                    {kpiStats.savingsRate !== null && kpiStats.savingsRate > 0 ? (
                      <span
                        className="hero-flow-in"
                        style={{
                          width: Math.max(8, Math.min(100, kpiStats.savingsRate)) + "%",
                        }}
                      />
                    ) : (
                      <>
                        {kpiStats.inflowRatio > 0 && (
                          <span
                            className="hero-flow-in"
                            style={{ width: kpiStats.inflowRatio + "%" }}
                          />
                        )}
                        {kpiStats.outflowRatio > 0 && (
                          <span
                            className="hero-flow-out"
                            style={{ width: kpiStats.outflowRatio + "%" }}
                          />
                        )}
                      </>
                    )}
                  </div>
                ) : (
                  <span className="hero-flow-empty" />
                )}
              </div>
              <p className="hero-foot-meta">
                {activePeriodLabel} · {kpiStats.inflowCount + kpiStats.expenseCount} settled
                {kpiStats.openCount > 0 ? ` · ${kpiStats.openCount} open` : ""}
              </p>
            </div>

            <div
              className="kpi-card is-inflow is-interactive"
              role="button"
              tabIndex={0}
              title="View settled inflows in Ledger"
              onClick={() => onFilterTransactions("income")}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onFilterTransactions("income");
                }
              }}
            >
              <div className="kpi-card-top">
                <span className="kpi-label">Cash in</span>
                <span className="kpi-icon-badge is-in" aria-hidden="true">
                  <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
                    <path
                      d="M4.5 11.5 11.5 4.5M11.5 4.5H6.25M11.5 4.5v5.25"
                      stroke="currentColor"
                      strokeWidth="1.8"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </span>
              </div>
              <div className="kpi-figure is-in">
                <OpticalMoney value={money(currentOverview.income, currentOverview.currency)} />
              </div>
              <p className="kpi-caption">
                {kpiStats.inflowCount > 0
                  ? `${kpiStats.inflowCount} ${kpiStats.inflowCount === 1 ? "inflow" : "inflows"} settled`
                  : "No paid inflows"}
              </p>
            </div>

            <div
              className="kpi-card is-outflow is-interactive"
              role="button"
              tabIndex={0}
              title="View settled expenses in Ledger"
              onClick={() => onFilterTransactions("expense")}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onFilterTransactions("expense");
                }
              }}
            >
              <div className="kpi-card-top">
                <span className="kpi-label">Cash out</span>
                <span className="kpi-icon-badge is-out" aria-hidden="true">
                  <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
                    <path
                      d="M4.5 4.5 11.5 11.5M11.5 11.5H6.25M11.5 11.5V6.25"
                      stroke="currentColor"
                      strokeWidth="1.8"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </span>
              </div>
              <div className="kpi-figure is-out">
                <OpticalMoney value={money(currentOverview.expenses, currentOverview.currency)} />
              </div>
              <p className="kpi-caption">
                {kpiStats.expenseCount > 0 ? (
                  <>
                    {kpiStats.expenseCount}{" "}
                    {kpiStats.expenseCount === 1 ? "expense" : "expenses"}
                    <span className="kpi-caption-avg">
                      {" "}
                      · avg {formatCents(kpiStats.avgExpenseCents, currentOverview.currency)}
                    </span>
                  </>
                ) : (
                  "No paid expenses"
                )}
              </p>
            </div>

            <div
              className="kpi-card is-unpaid is-interactive"
              role="button"
              tabIndex={0}
              title="View open and pending items in Ledger"
              onClick={() => onFilterTransactions("pending")}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onFilterTransactions("pending");
                }
              }}
            >
              <div className="kpi-card-top">
                <span className="kpi-label">Unpaid</span>
                <span className="kpi-icon-badge is-open" aria-hidden="true">
                  <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
                    <circle cx="8" cy="8" r="5.5" stroke="currentColor" strokeWidth="1.7" />
                    <path
                      d="M8 5.1v3.1l2.15 1.25"
                      stroke="currentColor"
                      strokeWidth="1.7"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </span>
              </div>
              <div className="kpi-figure is-open">
                <OpticalMoney value={unpaid.formatted} />
              </div>
              <p className="kpi-caption">
                {kpiStats.openCount > 0
                  ? `${kpiStats.openCount} ${kpiStats.openCount === 1 ? "open item" : "open items"} pending`
                  : "All items settled"}
              </p>
            </div>
          </>
        ) : (
          !overviewError && <SkeletonKpiDeck />
        )}
      </section>

      {/* Band 2: Interactive SVG Analytics Studio (Minimizable) */}
      {currentOverview ? (
        <AnalyticsChart
          overview={currentOverview}
          startDate={activeStartDate}
          endDate={activeEndDate}
          periodLabel={activePeriodLabel}
          selectedCategory={categoryFilter}
          onSelectCategory={onSelectCategory}
          taxonomy={taxonomy}
          collapsed={analyticsCollapsed}
          onToggleCollapse={onToggleAnalyticsCollapse}
        />
      ) : (
        !overviewError && <SkeletonAnalytics />
      )}

      {/* Band 3: Clean 2-Column Focused Row (Compact Upload + Recent Activity) */}
      <div className="overview-bottom-row">
        <UploadCard collapsible {...uploadCardProps} />

        <section className="card recent-card" id="entries" aria-labelledby="recent-heading">
          <div className="card-head recent-head">
            <div className="card-title-group">
              <h2 id="recent-heading">Recent activity</h2>
              <span className="count-pill">{currentOverview?.entries.length ?? 0}</span>
              {categoryFilter && (
                <button
                  type="button"
                  className="filter-pill filter-pill-category"
                  onClick={() => onSelectCategory(null)}
                >
                  {getCategoryMeta(categoryFilter, null, taxonomy).label} ×
                </button>
              )}
            </div>

            <div className="recent-head-actions">
              <button
                type="button"
                className="btn-compact btn-compact-ghost"
                onClick={() => onNavigate("transactions")}
              >
                View all →
              </button>
            </div>
          </div>

          {entryActionError && (
            <p className="msg-error" role="alert" style={{ marginBottom: "0.75rem" }}>
              {entryActionError}
            </p>
          )}

          <div className="entries-region" tabIndex={0} role="region" aria-label="Approved entries">
            {!currentOverview && !overviewError ? (
              <SkeletonEntriesTable rows={4} />
            ) : recentEntries.length > 0 ? (
              <ul className="recent-list">
                {recentEntries.map((entry) => {
                  const paid = isPaidInPeriod(entry, activeEndDate, month);
                  const dateIso = paid ? entry.paid_on : entry.issued_on;
                  const catMeta = getCategoryMeta(entry.category, entry.direction, taxonomy);
                  const label = entry.counterparty ?? entry.description ?? "View original";
                  const isMarking = markingPaidId === entry.id;
                  const baseHint = convertedBaseHint(entry, activeCurrency, fxRates);

                  return (
                    <li className="recent-row" key={entry.id}>
                      <div className="recent-row-left">
                        <span
                          className={"cat-avatar recent-avatar " + catMeta.tone}
                          aria-hidden="true"
                        >
                          <CategoryIcon icon={catMeta.icon} size={16} />
                        </span>
                        <div className="recent-row-copy">
                          <a
                            className="entry-link"
                            href={originalUrl(entry.document_id)}
                            target="_blank"
                            rel="noreferrer"
                          >
                            {label}
                          </a>
                          <div className="recent-row-meta">
                            <span className={"category-chip " + catMeta.tone}>
                              {catMeta.label}
                            </span>
                            {(entry.subscription_id || entry.is_recurring) && (
                              <button
                                type="button"
                                className="recurring-badge"
                                title="Open recurring subscriptions"
                                onClick={() => onNavigate("subscriptions")}
                              >
                                <SubscriptionNavIcon size={12} />
                                <span>{entry.cadence_label || "Recurring"}</span>
                              </button>
                            )}
                            <span>{shortDate(dateIso)}</span>
                            {!paid && <span className="status-pill is-open">Pending</span>}
                          </div>
                        </div>
                      </div>

                      <div className="recent-row-right">
                        <div className="amount-stack">
                          <span
                            className={
                              "recent-amount" +
                              (entry.direction === "income" ? " is-income" : "")
                            }
                          >
                            {money(entry.amount, entry.currency)}
                          </span>
                          {baseHint && <span className="fx-base-pill">{baseHint}</span>}
                        </div>
                        <div className="recent-row-actions">
                          {!paid && (
                            <button
                              type="button"
                              className="mark-paid-pill"
                              disabled={isMarking}
                              onClick={() => onQuickMarkPaid(entry)}
                            >
                              {isMarking ? "Saving…" : "Mark paid"}
                            </button>
                          )}
                          <button
                            type="button"
                            className="row-edit-btn"
                            onClick={() =>
                              onOpenInspector(entry.document_id, {
                                fallbackName: label,
                                entry,
                                tab: "edit",
                              })
                            }
                          >
                            Edit
                          </button>
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <div className="empty-box">
                {categoryFilter ? (
                  <>
                    <p>
                      No entries in {getCategoryMeta(categoryFilter, null, taxonomy).label} for{" "}
                      {activePeriodLabel || "this period"}.
                    </p>
                    <button
                      type="button"
                      className="btn-compact btn-compact-secondary"
                      onClick={() => onSelectCategory(null)}
                    >
                      Show all entries
                    </button>
                  </>
                ) : (
                  <>
                    <p>
                      No approved entries in {activePeriodLabel || "this period"} yet. Upload a
                      receipt or add one by hand.
                    </p>
                    <button
                      type="button"
                      className="btn-compact btn-compact-brand"
                      onClick={onOpenManualDrawer}
                    >
                      Add manual entry
                    </button>
                  </>
                )}
              </div>
            )}
          </div>
        </section>
      </div>
    </>
  );
}

"use client";

import { useMemo, useState } from "react";

import { resolveTaxonomy } from "@/lib/categories";
import { formatCents } from "@/lib/ledger";
import { CashFlowChart } from "./analytics/cash-flow-chart";
import { CategoriesView } from "./analytics/categories-view";
import {
  DOT_INFLOW,
  DOT_OPEN,
  aggregateCashFlowAndSplit,
  resolvePeriodBounds,
} from "./analytics/data";
import { FlowSplitView } from "./analytics/flow-split-view";
import type { AnalyticsChartProps, AnalyticsMode } from "./analytics/types";

export type { AnalyticsChartProps } from "./analytics/types";

export function AnalyticsChart({
  overview,
  startDate,
  endDate,
  periodLabel,
  selectedCategory,
  onSelectCategory,
  taxonomy,
  collapsed,
  onToggleCollapse,
}: AnalyticsChartProps) {
  const [mode, setMode] = useState<AnalyticsMode>("cashflow");
  const [internalCollapsed, setInternalCollapsed] = useState(false);

  const isCollapsed = collapsed ?? internalCollapsed;
  const handleToggleCollapse =
    onToggleCollapse ?? (() => setInternalCollapsed((prev) => !prev));

  const currency = overview.currency || "USD";
  const entries = overview.entries;
  const activeTaxonomy = useMemo(() => resolveTaxonomy(taxonomy), [taxonomy]);

  const { resolvedStart, resolvedEnd, spanDays } = useMemo(
    () =>
      resolvePeriodBounds(
        overview.month,
        overview.start_date,
        overview.end_date,
        startDate,
        endDate,
      ),
    [startDate, endDate, overview.month, overview.start_date, overview.end_date],
  );

  const { cashFlowBuckets, insights, splitStats } = useMemo(
    () =>
      aggregateCashFlowAndSplit({
        entries,
        income: overview.income,
        expenses: overview.expenses,
        openIncome: overview.open_income,
        openExpenses: overview.open_expenses,
        currency,
        resolvedStart,
        resolvedEnd,
        spanDays,
        activeTaxonomy,
      }),
    [
      entries,
      overview.income,
      overview.expenses,
      overview.open_income,
      overview.open_expenses,
      currency,
      resolvedStart,
      resolvedEnd,
      spanDays,
      activeTaxonomy,
    ],
  );

  return (
    <section className="card analytics-card" aria-labelledby="analytics-heading">
      <div className="analytics-card-head">
        <div className="analytics-title-group">
          <h2 id="analytics-heading">Financial analytics</h2>
          <span className="analytics-period-pill">
            {periodLabel}
            {entries.length > 0 && (
              <> · {entries.length === 1 ? "1 entry" : `${entries.length} entries`}</>
            )}
          </span>
        </div>

        <div className="analytics-head-controls">
          <div className="analytics-mode-tabs" role="tablist" aria-label="Analytics mode">
            <button
              type="button"
              role="tab"
              aria-selected={mode === "cashflow"}
              className={"analytics-mode-tab" + (mode === "cashflow" ? " is-active" : "")}
              onClick={() => setMode("cashflow")}
            >
              Cash Flow
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "categories"}
              className={"analytics-mode-tab" + (mode === "categories" ? " is-active" : "")}
              onClick={() => setMode("categories")}
            >
              Categories
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "split"}
              className={"analytics-mode-tab" + (mode === "split" ? " is-active" : "")}
              onClick={() => setMode("split")}
            >
              Flow Split
            </button>
          </div>
        </div>

        <button
          type="button"
          className={"panel-collapse-btn" + (isCollapsed ? " is-collapsed" : "")}
          aria-expanded={!isCollapsed}
          aria-label={isCollapsed ? "Expand financial analytics" : "Minimize financial analytics"}
          title={isCollapsed ? "Expand analytics" : "Minimize analytics"}
          onClick={handleToggleCollapse}
        >
          <svg
            className="panel-collapse-chevron"
            width="16"
            height="16"
            viewBox="0 0 16 16"
            fill="none"
            aria-hidden="true"
          >
            <path
              d="M4.25 10L8 6.25L11.75 10"
              stroke="currentColor"
              strokeWidth="1.65"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </button>
      </div>

      <div
        className={"panel-collapsible" + (isCollapsed ? " is-collapsed" : "")}
        aria-hidden={isCollapsed || undefined}
      >
        <div className="panel-collapsible-inner">
          <div className="analytics-body">
            {entries.length === 0 ? (
              <div className="analytics-empty">
                <svg
                  className="analytics-empty-icon"
                  width="28"
                  height="28"
                  viewBox="0 0 28 28"
                  fill="none"
                  aria-hidden="true"
                >
                  <path
                    d="M4.5 21.5h19M7 18v-5.5M12 18V9.5M17 18v-7M22 18v-10"
                    stroke="currentColor"
                    strokeWidth="1.75"
                    strokeLinecap="round"
                  />
                </svg>
                <p>
                  No approved entries in {periodLabel} yet. Upload a receipt or add one by hand to
                  see charts here.
                </p>
              </div>
            ) : (
              <>
                <div className="analytics-insights-strip" role="list" aria-label="Period insights">
                  <div className="analytics-insight-pill is-top-category" role="listitem">
                    <span className="analytics-insight-label">Top category</span>
                    <span className="analytics-insight-value">
                      {insights.topCategory ? (
                        <>
                          <span className="analytics-insight-cat-row">
                            <span
                              className="analytics-insight-dot"
                              style={{ backgroundColor: insights.topCategory.dotColor }}
                              aria-hidden="true"
                            />
                            <span className="analytics-insight-name">
                              {insights.topCategory.label}
                            </span>
                          </span>
                          <span className="analytics-insight-figure">
                            {formatCents(insights.topCategory.totalCents, currency)}
                          </span>
                        </>
                      ) : (
                        "-"
                      )}
                    </span>
                  </div>

                  <div className="analytics-insight-pill" role="listitem">
                    <span className="analytics-insight-label">Avg transaction</span>
                    <span className="analytics-insight-value analytics-insight-figure">
                      {formatCents(insights.avgTxCents, currency)}
                    </span>
                  </div>

                  <div className="analytics-insight-pill" role="listitem">
                    <span className="analytics-insight-label">Daily pace</span>
                    <span className="analytics-insight-value analytics-insight-figure">
                      {formatCents(insights.dailyPaceCents, currency)}
                      <span className="analytics-insight-unit">/day</span>
                    </span>
                  </div>

                  <div className="analytics-insight-pill" role="listitem">
                    <span className="analytics-insight-label">Settlement rate</span>
                    <span className="analytics-insight-value">
                      <span
                        className="analytics-insight-dot"
                        style={{
                          backgroundColor:
                            insights.openEntryCount === 0 ? DOT_INFLOW : DOT_OPEN,
                        }}
                        aria-hidden="true"
                      />
                      <span className="analytics-insight-figure">
                        {insights.openEntryCount === 0
                          ? "100% settled"
                          : `${insights.settledPct}% · ${insights.openEntryCount} open`}
                      </span>
                    </span>
                  </div>
                </div>

                {mode === "cashflow" && (
                  <CashFlowChart
                    cashFlowBuckets={cashFlowBuckets}
                    periodLabel={periodLabel}
                    currency={currency}
                  />
                )}

                {mode === "categories" && (
                  <CategoriesView
                    entries={entries}
                    periodLabel={periodLabel}
                    currency={currency}
                    resolvedEnd={resolvedEnd}
                    activeTaxonomy={activeTaxonomy}
                    selectedCategory={selectedCategory}
                    onSelectCategory={onSelectCategory}
                  />
                )}

                {mode === "split" && (
                  <FlowSplitView
                    splitStats={splitStats}
                    periodLabel={periodLabel}
                    currency={currency}
                  />
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}

"use client";

import { useMemo, useState } from "react";

import { formatCents } from "@/lib/ledger";
import {
  DOT_INFLOW,
  DOT_OPEN,
  DOT_OUTFLOW,
  computeMarginGaugeInflowPct,
  computeSplitPercentages,
} from "./data";
import type { SplitSegmentKey, SplitStats } from "./types";

export type FlowSplitViewProps = {
  splitStats: SplitStats;
  periodLabel: string;
  currency: string;
};

export function FlowSplitView({
  splitStats,
  periodLabel,
  currency,
}: FlowSplitViewProps) {
  const [hoveredSplit, setHoveredSplit] = useState<SplitSegmentKey | null>(null);
  const [pinnedSplit, setPinnedSplit] = useState<SplitSegmentKey | null>(null);

  const splitPercentages = useMemo(
    () => computeSplitPercentages(splitStats),
    [splitStats],
  );

  const marginGaugeInflowPct = useMemo(
    () => computeMarginGaugeInflowPct(splitStats),
    [splitStats],
  );

  const activeSplit = hoveredSplit ?? pinnedSplit;

  function togglePinnedSplit(key: SplitSegmentKey) {
    setPinnedSplit((prev) => {
      const next = prev === key ? null : key;
      if (next === null) {
        setHoveredSplit(null);
      }
      return next;
    });
  }

  return (
    <div
      className="analytics-split-panel"
      role="tabpanel"
      aria-label="Flow split and cash margin"
      onMouseLeave={() => setHoveredSplit(null)}
    >
      <div className="analytics-split-bar-wrap">
        <div className="analytics-split-bar-head">
          <span className="analytics-split-bar-label">Cash flow breakdown</span>
          <span className="analytics-split-bar-total">
            {formatCents(splitStats.grossFlowCents, currency)} total
          </span>
        </div>

        <div
          className="analytics-split-bar"
          role="group"
          aria-label="Proportion of settled inflow, settled outflow, and open items"
        >
          {splitStats.settledInCents > 0 && (
            <button
              type="button"
              className={
                "analytics-split-seg is-inflow" +
                (activeSplit === "inflow" ? " is-active" : "") +
                (activeSplit && activeSplit !== "inflow" ? " is-dimmed" : "")
              }
              style={{ flexGrow: splitStats.settledInCents }}
              aria-pressed={pinnedSplit === "inflow"}
              aria-label={`Settled inflow: ${formatCents(splitStats.settledInCents, currency)} (${splitPercentages.inflow}%)`}
              onMouseEnter={() => setHoveredSplit("inflow")}
              onFocus={() => setHoveredSplit("inflow")}
              onBlur={() => setHoveredSplit(null)}
              onClick={() => togglePinnedSplit("inflow")}
              onKeyDown={(event) => {
                if (event.key === "Escape") {
                  setPinnedSplit(null);
                  setHoveredSplit(null);
                }
              }}
            />
          )}
          {splitStats.settledOutCents > 0 && (
            <button
              type="button"
              className={
                "analytics-split-seg is-outflow" +
                (activeSplit === "outflow" ? " is-active" : "") +
                (activeSplit && activeSplit !== "outflow" ? " is-dimmed" : "")
              }
              style={{ flexGrow: splitStats.settledOutCents }}
              aria-pressed={pinnedSplit === "outflow"}
              aria-label={`Settled outflow: ${formatCents(splitStats.settledOutCents, currency)} (${splitPercentages.outflow}%)`}
              onMouseEnter={() => setHoveredSplit("outflow")}
              onFocus={() => setHoveredSplit("outflow")}
              onBlur={() => setHoveredSplit(null)}
              onClick={() => togglePinnedSplit("outflow")}
              onKeyDown={(event) => {
                if (event.key === "Escape") {
                  setPinnedSplit(null);
                  setHoveredSplit(null);
                }
              }}
            />
          )}
          {splitStats.openTotalCents > 0 && (
            <button
              type="button"
              className={
                "analytics-split-seg is-open" +
                (activeSplit === "open" ? " is-active" : "") +
                (activeSplit && activeSplit !== "open" ? " is-dimmed" : "")
              }
              style={{ flexGrow: splitStats.openTotalCents }}
              aria-pressed={pinnedSplit === "open"}
              aria-label={`Open and pending: ${formatCents(splitStats.openTotalCents, currency)} (${splitPercentages.open}%)`}
              onMouseEnter={() => setHoveredSplit("open")}
              onFocus={() => setHoveredSplit("open")}
              onBlur={() => setHoveredSplit(null)}
              onClick={() => togglePinnedSplit("open")}
              onKeyDown={(event) => {
                if (event.key === "Escape") {
                  setPinnedSplit(null);
                  setHoveredSplit(null);
                }
              }}
            />
          )}
        </div>
      </div>

      <div className="analytics-split-grid">
        <button
          type="button"
          className={
            "analytics-split-tile is-inflow" +
            (activeSplit === "inflow" ? " is-active" : "") +
            (activeSplit && activeSplit !== "inflow" ? " is-dimmed" : "")
          }
          aria-pressed={pinnedSplit === "inflow"}
          onMouseEnter={() => setHoveredSplit("inflow")}
          onFocus={() => setHoveredSplit("inflow")}
          onBlur={() => setHoveredSplit(null)}
          onClick={() => togglePinnedSplit("inflow")}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              setPinnedSplit(null);
              setHoveredSplit(null);
            }
          }}
        >
          <div className="analytics-split-tile-head">
            <span className="analytics-split-tile-label">
              <span
                className="chart-legend-dot"
                style={{ backgroundColor: DOT_INFLOW }}
                aria-hidden="true"
              />
              Settled inflow
            </span>
            <span className="analytics-split-tile-pct">
              {splitPercentages.inflow}%
            </span>
          </div>
          <span className="analytics-split-tile-amount is-income">
            {formatCents(splitStats.settledInCents, currency)}
          </span>
          <span className="analytics-split-tile-meta">
            {splitStats.settledIncomeCount === 1
              ? "1 paid receipt"
              : `${splitStats.settledIncomeCount} paid receipts`}
          </span>
        </button>

        <button
          type="button"
          className={
            "analytics-split-tile is-outflow" +
            (activeSplit === "outflow" ? " is-active" : "") +
            (activeSplit && activeSplit !== "outflow" ? " is-dimmed" : "")
          }
          aria-pressed={pinnedSplit === "outflow"}
          onMouseEnter={() => setHoveredSplit("outflow")}
          onFocus={() => setHoveredSplit("outflow")}
          onBlur={() => setHoveredSplit(null)}
          onClick={() => togglePinnedSplit("outflow")}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              setPinnedSplit(null);
              setHoveredSplit(null);
            }
          }}
        >
          <div className="analytics-split-tile-head">
            <span className="analytics-split-tile-label">
              <span
                className="chart-legend-dot"
                style={{ backgroundColor: DOT_OUTFLOW }}
                aria-hidden="true"
              />
              Settled outflow
            </span>
            <span className="analytics-split-tile-pct">
              {splitPercentages.outflow}%
            </span>
          </div>
          <span className="analytics-split-tile-amount is-expense">
            {formatCents(splitStats.settledOutCents, currency)}
          </span>
          <span className="analytics-split-tile-meta">
            {splitStats.settledExpenseCount === 1
              ? "1 paid expense"
              : `${splitStats.settledExpenseCount} paid expenses`}
          </span>
        </button>

        <button
          type="button"
          className={
            "analytics-split-tile is-open" +
            (activeSplit === "open" ? " is-active" : "") +
            (activeSplit && activeSplit !== "open" ? " is-dimmed" : "")
          }
          aria-pressed={pinnedSplit === "open"}
          onMouseEnter={() => setHoveredSplit("open")}
          onFocus={() => setHoveredSplit("open")}
          onBlur={() => setHoveredSplit(null)}
          onClick={() => togglePinnedSplit("open")}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              setPinnedSplit(null);
              setHoveredSplit(null);
            }
          }}
        >
          <div className="analytics-split-tile-head">
            <span className="analytics-split-tile-label">
              <span
                className="chart-legend-dot"
                style={{ backgroundColor: DOT_OPEN }}
                aria-hidden="true"
              />
              Open &amp; pending
            </span>
            <span className="analytics-split-tile-pct">
              {splitPercentages.open}%
            </span>
          </div>
          <span className="analytics-split-tile-amount is-open">
            {formatCents(splitStats.openTotalCents, currency)}
          </span>
          <span className="analytics-split-tile-meta">
            {splitStats.openEntryCount === 0
              ? "All items settled"
              : `${formatCents(splitStats.openInCents, currency)} in · ${formatCents(splitStats.openOutCents, currency)} out`}
          </span>
        </button>
      </div>

      <div className="analytics-margin-band">
        <div className="analytics-margin-copy">
          <span className="analytics-margin-title">Net cash margin</span>
          <span className="analytics-margin-sub">
            Paid income compared with paid expenses in {periodLabel}
          </span>
        </div>

        <div className="analytics-margin-gauge-wrap">
          <div className="analytics-margin-track" aria-hidden="true">
            <span
              className="analytics-margin-fill is-inflow"
              style={{ width: `${marginGaugeInflowPct}%` }}
            />
            <span
              className="analytics-margin-fill is-outflow"
              style={{ width: `${100 - marginGaugeInflowPct}%` }}
            />
          </div>
          <div className="analytics-margin-readout">
            <span
              className={
                "analytics-margin-net is-" + splitStats.netSummary.sign
              }
            >
              {splitStats.netSummary.formatted}
            </span>
            <span className="analytics-margin-badge">
              {splitStats.marginPct === null
                ? "No settled flow"
                : `${splitStats.marginPct > 0 ? "+" : ""}${splitStats.marginPct}% margin`}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}

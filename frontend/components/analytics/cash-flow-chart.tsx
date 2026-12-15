"use client";

import { useMemo, useState, type CSSProperties } from "react";

import { formatCents } from "@/lib/ledger";
import {
  COLOR_INFLOW,
  COLOR_NET,
  COLOR_OPEN,
  COLOR_OUTFLOW,
  PAD_LEFT,
  PAD_RIGHT,
  PAD_TOP,
  PLOT_H,
  VIEW_H,
  VIEW_W,
  buildCashFlowPlot,
  formatAxisCurrency,
  formatSignedCents,
} from "./data";
import type { CashFlowBucket, CashFlowSeriesKey } from "./types";

export type CashFlowChartProps = {
  cashFlowBuckets: readonly CashFlowBucket[];
  periodLabel: string;
  currency: string;
};

export function CashFlowChart({
  cashFlowBuckets,
  periodLabel,
  currency,
}: CashFlowChartProps) {
  const [hoveredBucketIdx, setHoveredBucketIdx] = useState<number | null>(null);
  const [pinnedBucketIdx, setPinnedBucketIdx] = useState<number | null>(null);
  const [highlightedSeries, setHighlightedSeries] = useState<CashFlowSeriesKey | null>(null);
  const [pinnedSeries, setPinnedSeries] = useState<CashFlowSeriesKey | null>(null);

  const cashFlowPlot = useMemo(
    () => buildCashFlowPlot(cashFlowBuckets),
    [cashFlowBuckets],
  );

  if (!cashFlowPlot) return null;

  const activeBucketCandidate = hoveredBucketIdx ?? pinnedBucketIdx;
  const safeHoveredBucketIdx =
    activeBucketCandidate !== null && activeBucketCandidate < cashFlowBuckets.length
      ? activeBucketCandidate
      : null;
  const activeBucket =
    safeHoveredBucketIdx !== null ? cashFlowBuckets[safeHoveredBucketIdx] : null;
  const activePoint =
    safeHoveredBucketIdx !== null ? cashFlowPlot.points[safeHoveredBucketIdx] : null;
  const activeSeries = highlightedSeries ?? pinnedSeries;

  function togglePinnedSeries(series: CashFlowSeriesKey) {
    setPinnedSeries((prev) => {
      const next = prev === series ? null : series;
      if (next === null) {
        setHighlightedSeries(null);
      }
      return next;
    });
  }

  function togglePinnedBucket(idx: number) {
    setPinnedBucketIdx((prev) => {
      const next = prev === idx ? null : idx;
      if (next === null) {
        setHoveredBucketIdx(null);
      }
      return next;
    });
  }

  const tooltipLeftPct = activePoint ? (activePoint.x / VIEW_W) * 100 : 50;
  const tooltipAlignClass =
    tooltipLeftPct > 64
      ? " is-flip-left"
      : tooltipLeftPct < 28
        ? " is-flip-right"
        : "";

  return (
    <div
      className={
        "analytics-cashflow-panel" +
        (activeSeries ? ` is-series-${activeSeries}` : "")
      }
      role="tabpanel"
      aria-label="Cash Flow chart"
    >
      {/* Compact inline mobile scrub readout strip (<= 640px; prevents tooltip clipping) */}
      {activeBucket && (
        <div
          className="analytics-mobile-scrub"
          role="status"
          aria-live="polite"
        >
          <div className="analytics-mobile-scrub-head">
            <span className="analytics-mobile-scrub-period">
              {activeBucket.fullLabel}
            </span>
            <span className="analytics-mobile-scrub-meta">
              {activeBucket.count === 1
                ? "1 entry"
                : `${activeBucket.count} entries`}
              {pinnedBucketIdx !== null && (
                <button
                  type="button"
                  className="analytics-mobile-scrub-clear"
                  aria-label="Clear pinned period readout"
                  onClick={() => {
                    setPinnedBucketIdx(null);
                    setHoveredBucketIdx(null);
                  }}
                >
                  ×
                </button>
              )}
            </span>
          </div>
          <div className="analytics-mobile-scrub-metrics">
            <span className="analytics-mobile-scrub-metric is-income">
              <span
                className="chart-legend-dot"
                style={{ backgroundColor: COLOR_INFLOW }}
                aria-hidden="true"
              />
              In {formatCents(activeBucket.inflowCents, currency)}
            </span>
            <span className="analytics-mobile-scrub-metric is-expense">
              <span
                className="chart-legend-dot"
                style={{ backgroundColor: COLOR_OUTFLOW }}
                aria-hidden="true"
              />
              Out {formatCents(activeBucket.outflowCents, currency)}
            </span>
            {activeBucket.openCents > 0 && (
              <span className="analytics-mobile-scrub-metric is-open">
                <span
                  className="chart-legend-dot"
                  style={{ backgroundColor: COLOR_OPEN }}
                  aria-hidden="true"
                />
                Open {formatCents(activeBucket.openCents, currency)}
              </span>
            )}
            <span
              className={
                "analytics-mobile-scrub-metric is-net" +
                (activeBucket.netCents > 0
                  ? " is-income"
                  : activeBucket.netCents < 0
                    ? " is-expense"
                    : "")
              }
            >
              Net {formatSignedCents(activeBucket.netCents, currency)}
            </span>
          </div>
        </div>
      )}

      <div
        className="analytics-svg-stage"
        onMouseLeave={() => setHoveredBucketIdx(null)}
      >
        <svg
          className="analytics-cashflow-svg"
          viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
          role="img"
          aria-label={`Cash flow chart for ${periodLabel}`}
        >
          <defs>
            <linearGradient id="analytics-net-area-grad" x1="0" y1="0" x2="0" y2="1">
              <stop
                offset="0%"
                stopColor="var(--chart-area-top, #9ad929)"
                stopOpacity="var(--chart-area-top-opacity, 0.24)"
              />
              <stop
                offset="100%"
                stopColor="var(--chart-area-bottom, #9ad929)"
                stopOpacity="0"
              />
            </linearGradient>
          </defs>

          {/* Horizontal dashed gridlines & Y-axis currency ticks */}
          {cashFlowPlot.ticks.map((tick) => {
            const y = cashFlowPlot.toY(tick);
            const isZero = tick === 0;
            return (
              <g key={tick}>
                <line
                  x1={PAD_LEFT}
                  x2={VIEW_W - PAD_RIGHT}
                  y1={y}
                  y2={y}
                  className={
                    isZero ? "analytics-grid-zero" : "analytics-grid-line"
                  }
                />
                <text
                  x={PAD_LEFT - 10}
                  y={y + 4}
                  textAnchor="end"
                  className="analytics-axis-label"
                >
                  {formatAxisCurrency(tick, currency, cashFlowPlot.showDecimals)}
                </text>
              </g>
            );
          })}

          {/* Subtle vertical ruler ticks behind spline & paired columns */}
          <g className="analytics-ruler-layer" aria-hidden="true">
            {cashFlowPlot.rulerTicks.map((tick, idx) => (
              <line
                key={`ruler-${idx}`}
                x1={tick.x.toFixed(1)}
                x2={tick.x.toFixed(1)}
                y1={tick.y1.toFixed(1)}
                y2={tick.y2.toFixed(1)}
                className={
                  "analytics-ruler-tick" + (tick.isMajor ? " is-major" : "")
                }
              />
            ))}
          </g>

          {/* Soft active-column spotlight band behind active bucket */}
          {safeHoveredBucketIdx !== null && (
            <rect
              x={PAD_LEFT + safeHoveredBucketIdx * cashFlowPlot.slotW}
              y={PAD_TOP - 4}
              width={cashFlowPlot.slotW}
              height={PLOT_H + 8}
              rx={8}
              className="analytics-slot-wash"
              aria-hidden="true"
            />
          )}

          {/* Soft vertical gradient cumulative net area fill */}
          {cashFlowPlot.areaPath && (
            <path
              d={cashFlowPlot.areaPath}
              fill="url(#analytics-net-area-grad)"
              className={
                "analytics-net-area" +
                (activeSeries && activeSeries !== "net" ? " is-series-dimmed" : "") +
                (activeSeries === "net" ? " is-series-focus" : "")
              }
            />
          )}

          {/* Grouped bars: Inflow, Outflow, Open (rounded-cap paired columns) */}
          {cashFlowBuckets.map((bucket, idx) => {
            const cx = cashFlowPlot.points[idx].x;
            const isHovered = safeHoveredBucketIdx === idx;
            const isDominant =
              safeHoveredBucketIdx !== null
                ? isHovered
                : idx === cashFlowPlot.dominantIdx;
            const isDimmed = safeHoveredBucketIdx !== null && !isHovered;

            const bars: {
              key: string;
              series: CashFlowSeriesKey;
              cents: number;
              fill: string;
            }[] = [];
            if (bucket.inflowCents > 0) {
              bars.push({
                key: "in",
                series: "inflow",
                cents: bucket.inflowCents,
                fill: COLOR_INFLOW,
              });
            }
            if (bucket.outflowCents > 0) {
              bars.push({
                key: "out",
                series: "outflow",
                cents: bucket.outflowCents,
                fill: COLOR_OUTFLOW,
              });
            }
            if (bucket.openCents > 0) {
              bars.push({
                key: "open",
                series: "open",
                cents: bucket.openCents,
                fill: COLOR_OPEN,
              });
            }

            const barGap = 3.5;
            const count = Math.max(1, bars.length);
            const barW = Math.max(
              6,
              Math.min(16, (cashFlowPlot.groupMaxW - barGap * (count - 1)) / count),
            );
            const totalW = bars.length * barW + Math.max(0, bars.length - 1) * barGap;
            const startX = cx - totalW / 2;

            return (
              <g
                key={bucket.key}
                className={
                  "analytics-bar-group" +
                  (isHovered ? " is-active" : "") +
                  (isDominant ? " is-dominant" : "") +
                  (isDimmed ? " is-dimmed" : "")
                }
              >
                {bars.map((bar, barIdx) => {
                  const topY = cashFlowPlot.toY(bar.cents);
                  const barH = Math.max(6, cashFlowPlot.yZero - topY);
                  const x = startX + barIdx * (barW + barGap);
                  const seriesDimmed =
                    activeSeries !== null && activeSeries !== bar.series;
                  const seriesFocused = activeSeries === bar.series;
                  return (
                    <rect
                      key={bar.key}
                      x={x}
                      y={cashFlowPlot.yZero - barH}
                      width={barW}
                      height={barH}
                      rx={Math.min(8, barW / 2)}
                      fill={bar.fill}
                      style={
                        {
                          "--bar-delay": `${Math.min(idx, 12) * 18}ms`,
                        } as CSSProperties
                      }
                      className={
                        `analytics-bar-rect is-bar-${bar.key}` +
                        (seriesDimmed ? " is-series-dimmed" : "") +
                        (seriesFocused ? " is-series-focus" : "")
                      }
                    />
                  );
                })}
              </g>
            );
          })}

          {/* Vertical crosshair hairline on active bucket */}
          {activePoint && (
            <line
              x1={activePoint.x}
              x2={activePoint.x}
              y1={PAD_TOP - 4}
              y2={PAD_TOP + PLOT_H}
              className="analytics-crosshair"
            />
          )}

          {/* Smooth cumulative net cubic Bezier spline */}
          {cashFlowPlot.linePath && cashFlowBuckets.length >= 2 && (
            <path
              d={cashFlowPlot.linePath}
              fill="none"
              stroke={COLOR_NET}
              strokeWidth={activeSeries === "net" ? "2.75" : "2.25"}
              strokeLinecap="round"
              strokeLinejoin="round"
              className={
                "analytics-net-line" +
                (activeSeries && activeSeries !== "net" ? " is-series-dimmed" : "") +
                (activeSeries === "net" ? " is-series-focus" : "")
              }
            />
          )}

          {/* Data point markers */}
          {cashFlowPlot.points.map((pt, idx) => {
            const isHovered = safeHoveredBucketIdx === idx;
            return (
              <g
                key={cashFlowBuckets[idx].key}
                className={
                  "analytics-point-group" +
                  (activeSeries && activeSeries !== "net" ? " is-series-dimmed" : "") +
                  (activeSeries === "net" ? " is-series-focus" : "")
                }
              >
                {isHovered && (
                  <circle
                    cx={pt.x}
                    cy={pt.y}
                    r={9.5}
                    fill={COLOR_NET}
                    fillOpacity="0.16"
                    className="analytics-point-halo"
                  />
                )}
                <circle
                  cx={pt.x}
                  cy={pt.y}
                  r={isHovered ? 5.4 : 3.6}
                  fill="var(--chart-node-fill, #0c0e0c)"
                  stroke={COLOR_NET}
                  strokeWidth={isHovered ? 2.5 : 2}
                  className="analytics-point-dot"
                />
              </g>
            );
          })}

          {/* X-axis tick labels */}
          {cashFlowBuckets.map((bucket, idx) => {
            const showLabel =
              idx === 0 ||
              idx === cashFlowBuckets.length - 1 ||
              idx % cashFlowPlot.labelStep === 0;
            if (!showLabel) return null;
            const cx = cashFlowPlot.points[idx].x;
            const isHovered = safeHoveredBucketIdx === idx;
            return (
              <text
                key={`lbl-${bucket.key}`}
                x={cx}
                y={VIEW_H - 10}
                textAnchor="middle"
                className={
                  "analytics-axis-label" + (isHovered ? " is-active" : "")
                }
              >
                {bucket.axisLabel}
              </text>
            );
          })}

          {/* Interactive hover & keyboard focus hit zones */}
          {cashFlowBuckets.map((bucket, idx) => {
            const x = PAD_LEFT + idx * cashFlowPlot.slotW;
            return (
              <rect
                key={`hit-${bucket.key}`}
                x={x}
                y={PAD_TOP - 6}
                width={cashFlowPlot.slotW}
                height={PLOT_H + 12}
                fill="transparent"
                className="analytics-hit-zone"
                tabIndex={0}
                role="button"
                aria-pressed={pinnedBucketIdx === idx}
                aria-label={`${bucket.fullLabel}: Cash in ${formatCents(bucket.inflowCents, currency)}, Cash out ${formatCents(bucket.outflowCents, currency)}, Open ${formatCents(bucket.openCents, currency)}, Net ${formatSignedCents(bucket.netCents, currency)}`}
                onMouseEnter={() => setHoveredBucketIdx(idx)}
                onFocus={() => setHoveredBucketIdx(idx)}
                onBlur={() => setHoveredBucketIdx(null)}
                onClick={() => togglePinnedBucket(idx)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    togglePinnedBucket(idx);
                  } else if (event.key === "Escape") {
                    event.preventDefault();
                    setPinnedBucketIdx(null);
                    setHoveredBucketIdx(null);
                  }
                }}
              />
            );
          })}
        </svg>

        {/* Floating frosted-glass hover tooltip */}
        {activeBucket && activePoint && (
          <div
            className={"chart-glass-tooltip" + tooltipAlignClass}
            style={{ left: `${tooltipLeftPct.toFixed(2)}%` }}
            role="status"
            aria-live="polite"
          >
            <div className="chart-tooltip-head">
              <span className="chart-tooltip-period">{activeBucket.fullLabel}</span>
              <span className="chart-tooltip-count">
                {activeBucket.count === 1
                  ? "1 entry"
                  : `${activeBucket.count} entries`}
              </span>
            </div>
            <div className="chart-tooltip-rows">
              <div className="chart-tooltip-row">
                <span className="chart-tooltip-key">
                  <span
                    className="chart-legend-dot"
                    style={{ backgroundColor: COLOR_INFLOW }}
                  />
                  Cash in
                </span>
                <span className="chart-tooltip-val is-income">
                  {formatCents(activeBucket.inflowCents, currency)}
                </span>
              </div>
              <div className="chart-tooltip-row">
                <span className="chart-tooltip-key">
                  <span
                    className="chart-legend-dot"
                    style={{ backgroundColor: COLOR_OUTFLOW }}
                  />
                  Cash out
                </span>
                <span className="chart-tooltip-val is-expense">
                  {formatCents(activeBucket.outflowCents, currency)}
                </span>
              </div>
              <div className="chart-tooltip-row">
                <span className="chart-tooltip-key">
                  <span
                    className="chart-legend-dot"
                    style={{ backgroundColor: COLOR_OPEN }}
                  />
                  Open
                </span>
                <span className="chart-tooltip-val is-open">
                  {formatCents(activeBucket.openCents, currency)}
                </span>
              </div>
              <div className="chart-tooltip-divider" />
              <div className="chart-tooltip-row is-net">
                <span className="chart-tooltip-key">Net flow</span>
                <span
                  className={
                    "chart-tooltip-val" +
                    (activeBucket.netCents > 0
                      ? " is-income"
                      : activeBucket.netCents < 0
                        ? " is-expense"
                        : "")
                  }
                >
                  {formatSignedCents(activeBucket.netCents, currency)}
                </span>
              </div>
            </div>
          </div>
        )}
      </div>

      <div
        className="analytics-legend"
        role="group"
        aria-label="Chart legend — hover or click to spotlight a series"
        onMouseLeave={() => setHighlightedSeries(null)}
      >
        {(
          [
            { key: "inflow", label: "Cash in", color: COLOR_INFLOW, isLine: false },
            { key: "outflow", label: "Cash out", color: COLOR_OUTFLOW, isLine: false },
            { key: "open", label: "Open", color: COLOR_OPEN, isLine: false },
            { key: "net", label: "Cumulative net", color: COLOR_NET, isLine: true },
          ] as const
        ).map((item) => {
          const isSpot = activeSeries === item.key;
          const isMuted = activeSeries !== null && activeSeries !== item.key;
          return (
            <button
              key={item.key}
              type="button"
              className={
                "analytics-legend-item" +
                (isSpot ? " is-active" : "") +
                (isMuted ? " is-dimmed" : "")
              }
              aria-pressed={pinnedSeries === item.key}
              onMouseEnter={() => setHighlightedSeries(item.key)}
              onFocus={() => setHighlightedSeries(item.key)}
              onBlur={() => setHighlightedSeries(null)}
              onClick={() => togglePinnedSeries(item.key)}
            >
              <span
                className={item.isLine ? "chart-legend-line" : "chart-legend-dot"}
                style={{ backgroundColor: item.color }}
                aria-hidden="true"
              />
              <span>{item.label}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

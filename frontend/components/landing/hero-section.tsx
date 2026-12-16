"use client";

import Image from "next/image";
import { useMemo, useState } from "react";
import { formatCurrencyValue } from "../fx-converter";
import { ThemeToggle } from "../theme-toggle";
import {
  SPLINE_EQUALIZER_TICKS,
  TIMEFRAME_DATA,
  buildAreaPath,
  buildSmoothPath,
  splitFormattedCurrency,
  type ConvertedSampleReceipt,
  type SampleReceipt,
  type TimeframeKey,
} from "./data";

export function DiagonalArrowIcon({ size = 14 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.1"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M7 17 17 7" />
      <path d="M9 7h8v8" />
    </svg>
  );
}

export type LandingHeaderProps = {
  hasActiveSession: boolean;
  demoBusy: boolean;
  onTryDemo: () => Promise<void> | void;
  onOpenAuth: (mode: "login" | "signup") => void;
  onOpenDashboard?: () => void;
};

export function LandingHeader({
  hasActiveSession,
  demoBusy,
  onTryDemo,
  onOpenAuth,
  onOpenDashboard,
}: LandingHeaderProps) {
  return (
    <header className="lp-header">
      <div className="lp-container lp-header-inner">
        <a href="#top" className="lp-brand" aria-label="Budget Ledger">
          <img
            src="/brand-logo.png"
            alt=""
            width={32}
            height={32}
            className="lp-brand-logo"
          />
          <span className="lp-brand-name">Budget Ledger</span>
        </a>

        <nav className="lp-nav" aria-label="Landing page sections">
          <a href="#pipeline" className="lp-nav-link">
            How it works
          </a>
          <a href="#multi-currency" className="lp-nav-link">
            Currencies
          </a>
          <a href="#copilot" className="lp-nav-link">
            AI Copilot
          </a>
          <a href="#workspaces" className="lp-nav-link">
            Workspaces
          </a>
        </nav>

        <div className="lp-header-actions">
          <ThemeToggle compact />
          {hasActiveSession ? (
            <>
              <button
                type="button"
                className="lp-btn-ghost lp-header-signin"
                onClick={() => onOpenAuth("login")}
              >
                <span className="lp-label-full">Switch account</span>
                <span className="lp-label-short">Switch</span>
              </button>
              <button
                type="button"
                className="lp-btn-primary lp-header-demo"
                onClick={() => onOpenDashboard?.()}
              >
                <span className="lp-label-full">Open Dashboard</span>
                <span className="lp-label-short">Dashboard</span>
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                className="lp-btn-ghost lp-header-signin"
                onClick={() => onOpenAuth("login")}
              >
                Sign in
              </button>
              <button
                type="button"
                className="lp-btn-primary lp-header-demo"
                onClick={() => void onTryDemo()}
                disabled={demoBusy}
              >
                {demoBusy ? (
                  "Opening..."
                ) : (
                  <>
                    <span className="lp-label-full">Try live demo</span>
                    <span className="lp-label-short">Try demo</span>
                  </>
                )}
              </button>
            </>
          )}
        </div>
      </div>
    </header>
  );
}

export type LandingHeroSectionProps = {
  normalizedBase: string;
  hasActiveSession: boolean;
  demoBusy: boolean;
  onTryDemo: () => Promise<void> | void;
  onOpenAuth: (mode: "login" | "signup") => void;
  onOpenDashboard?: () => void;
  activeReceipt: SampleReceipt;
  receiptRowsConverted: readonly ConvertedSampleReceipt[];
  receiptUnitRate: number;
  onSelectReceipt: (id: string) => void;
};

export function LandingHeroSection({
  normalizedBase,
  hasActiveSession,
  demoBusy,
  onTryDemo,
  onOpenAuth,
  onOpenDashboard,
  activeReceipt,
  receiptRowsConverted,
  receiptUnitRate,
  onSelectReceipt,
}: LandingHeroSectionProps) {
  const [timeframe, setTimeframe] = useState<TimeframeKey>("month");
  const [hoveredPointIdx, setHoveredPointIdx] = useState<number | null>(null);

  const activeTimeframe = TIMEFRAME_DATA[timeframe];
  const activePointIdx =
    hoveredPointIdx !== null ? hoveredPointIdx : activeTimeframe.defaultIndex;
  const activePoint =
    activeTimeframe.points[activePointIdx] ??
    activeTimeframe.points[activeTimeframe.defaultIndex];

  const balanceParts = useMemo(
    () =>
      splitFormattedCurrency(
        formatCurrencyValue(activeTimeframe.balance, normalizedBase),
      ),
    [activeTimeframe.balance, normalizedBase],
  );

  const splinePath = useMemo(
    () => buildSmoothPath(activeTimeframe.points),
    [activeTimeframe.points],
  );
  const areaPath = useMemo(
    () => buildAreaPath(activeTimeframe.points, 152),
    [activeTimeframe.points],
  );

  // Radial progress arc geometry (r=68, circumference = 427.26)
  const arcRadius = 68;
  const arcCircumference = 2 * Math.PI * arcRadius;
  const activeSharePct = activeReceipt.sharePct + 26;
  const arcDashOffset =
    arcCircumference * (1 - Math.min(0.88, Math.max(0.28, activeSharePct / 100)));

  return (
    <section className="lp-hero" aria-labelledby="lp-hero-title">
      {/* Layer 0: Deep Botanical Moss Backdrop */}
      <div className="lp-hero-horizon" aria-hidden="true">
        {/* Both stay lazy: the browser never fetches the variant the theme hides. */}
        <Image
          src="/landing-moss-hero.png"
          alt=""
          width={1600}
          height={900}
          unoptimized
          loading="lazy"
          fetchPriority="high"
          className="lp-horizon-img lp-horizon-img-dark"
        />
        <Image
          src="/landing-moss-light.png"
          alt=""
          width={1600}
          height={900}
          unoptimized
          loading="lazy"
          fetchPriority="high"
          className="lp-horizon-img lp-horizon-img-light"
        />
        <div className="lp-horizon-fade" />
      </div>

      <div className="lp-hero-bottom-blend" aria-hidden="true" />

      <div className="lp-container lp-hero-content">
        <div className="lp-hero-copy">
          <h1 id="lp-hero-title" className="lp-hero-title lp-hero-rise lp-rise-1">
            All your receipts and currencies in one {normalizedBase} ledger.
          </h1>
          <p className="lp-hero-lead lp-hero-rise lp-rise-2">
            Upload PDFs, receipt photos, Word invoices, or text bills in 34
            currencies. Budget Ledger drafts each entry in {normalizedBase}{" "}
            for your review, and cites the source file whenever you ask a
            question.
          </p>

          <div className="lp-hero-cta-row lp-hero-rise lp-rise-3">
            {hasActiveSession ? (
              <>
                <button
                  type="button"
                  className="lp-btn-primary lp-btn-lg"
                  onClick={() => onOpenDashboard?.()}
                >
                  <span>Open Dashboard</span>
                  <span className="lp-cta-arrow" aria-hidden="true">
                    <DiagonalArrowIcon size={14} />
                  </span>
                </button>
                <button
                  type="button"
                  className="lp-btn-secondary lp-btn-lg"
                  onClick={() => onOpenAuth("signup")}
                >
                  Create workspace
                </button>
              </>
            ) : (
              <>
                <button
                  type="button"
                  className="lp-btn-primary lp-btn-lg"
                  onClick={() => void onTryDemo()}
                  disabled={demoBusy}
                >
                  <span>{demoBusy ? "Opening live demo..." : "Try live demo"}</span>
                  <span className="lp-cta-arrow" aria-hidden="true">
                    <DiagonalArrowIcon size={14} />
                  </span>
                </button>
                <button
                  type="button"
                  className="lp-btn-secondary lp-btn-lg"
                  onClick={() => onOpenAuth("signup")}
                >
                  Create workspace
                </button>
              </>
            )}
          </div>
        </div>

        {/* Architectural Layered Perspective Stage */}
        <div className="lp-hero-3d-scene lp-hero-rise lp-rise-4">
          <div className="lp-hero-3d-rig">
            {/* Layer 0: Recessed depth silhouette at translateZ(-36px) */}
            <div className="lp-stage-depth-plate" aria-hidden="true" />

            {/* Layer 1: Primary Translucent Obsidian / Alabaster Ledger Stage (translateZ(0)) */}
            <div className="lp-stage-frame">
              <div className="lp-stage-glare" aria-hidden="true" />

              <div className="lp-stage-left">
                <div className="lp-stage-top">
                  <div className="lp-balance-group">
                    <span className="lp-stage-label">
                      Net cash flow · {normalizedBase}
                    </span>
                    <div className="lp-balance-row">
                      <strong className="lp-balance-figure">
                        {balanceParts.whole}
                        {balanceParts.fraction && (
                          <span className="lp-balance-cents">
                            {balanceParts.fraction}
                          </span>
                        )}
                      </strong>
                      <span className="lp-balance-delta lp-mono">
                        {activeTimeframe.delta}
                      </span>
                    </div>
                  </div>

                  <div
                    className="lp-tf-pills"
                    role="tablist"
                    aria-label="Cash flow timeframe"
                  >
                    {(["day", "week", "month", "year"] as const).map((key) => {
                      const active = timeframe === key;
                      return (
                        <button
                          key={key}
                          type="button"
                          role="tab"
                          aria-selected={active}
                          className={"lp-tf-pill" + (active ? " is-active" : "")}
                          onClick={() => {
                            setTimeframe(key);
                            setHoveredPointIdx(null);
                          }}
                        >
                          {TIMEFRAME_DATA[key].label}
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Interactive SVG Spline with Vertical Equalizer Ticks + Crosshair */}
                <div
                  className="lp-spline-wrap"
                  onMouseLeave={() => setHoveredPointIdx(null)}
                >
                  <svg
                    viewBox="0 0 576 154"
                    className="lp-spline-svg"
                    role="img"
                    aria-label={`Interactive cash flow chart peaking at ${formatCurrencyValue(activePoint.value, normalizedBase)}`}
                  >
                    <defs>
                      <linearGradient
                        id="lpSplineFill"
                        x1="0"
                        y1="0"
                        x2="0"
                        y2="1"
                      >
                        <stop
                          offset="0%"
                          stopColor="var(--lp-chart-fill-start)"
                          stopOpacity="0.3"
                        />
                        <stop
                          offset="100%"
                          stopColor="var(--lp-chart-fill-end)"
                          stopOpacity="0"
                        />
                      </linearGradient>
                    </defs>

                    {/* Subtle vertical equalizer ticks */}
                    <g className="lp-spline-ticks" aria-hidden="true">
                      {SPLINE_EQUALIZER_TICKS.map((tick) => {
                        const nearActive = Math.abs(tick.x - activePoint.x) <= 22;
                        return (
                          <line
                            key={tick.x}
                            x1={tick.x}
                            y1={tick.top}
                            x2={tick.x}
                            y2={148}
                            className={
                              "lp-spline-tick" + (nearActive ? " is-accent" : "")
                            }
                          />
                        );
                      })}
                    </g>

                    <path d={areaPath} fill="url(#lpSplineFill)" />
                    <path
                      d={splinePath}
                      fill="none"
                      stroke="var(--lp-chart-stroke)"
                      strokeWidth="2"
                      strokeLinecap="round"
                    />

                    {/* Vertical dashed crosshair on active point */}
                    <line
                      x1={activePoint.x}
                      y1={activePoint.y}
                      x2={activePoint.x}
                      y2={150}
                      stroke="var(--lp-chart-crosshair)"
                      strokeWidth="1.2"
                      strokeDasharray="3 4"
                      className="lp-spline-crosshair"
                    />

                    {/* Floating readout pill */}
                    <g
                      className="lp-spline-readout"
                      transform={`translate(${Math.min(Math.max(activePoint.x - 46, 8), 476)}, ${Math.max(activePoint.y - 35, 3)})`}
                    >
                      <rect
                        width="92"
                        height="26"
                        rx="13"
                        className="lp-spline-pill-bg"
                      />
                      <text
                        x="46"
                        y="17"
                        textAnchor="middle"
                        className="lp-spline-pill-text lp-mono"
                      >
                        {formatCurrencyValue(activePoint.value, normalizedBase, 0)}
                      </text>
                    </g>

                    {/* Active point marker */}
                    <circle
                      cx={activePoint.x}
                      cy={activePoint.y}
                      r="6.5"
                      className="lp-spline-dot-ring"
                    />
                    <circle
                      cx={activePoint.x}
                      cy={activePoint.y}
                      r="3"
                      className="lp-spline-dot-core"
                    />

                    {/* Interactive hit zones */}
                    {activeTimeframe.points.map((pt, idx) => (
                      <rect
                        key={pt.label}
                        x={pt.x - 40}
                        y={0}
                        width={80}
                        height={154}
                        fill="transparent"
                        className="lp-spline-hit"
                        onMouseEnter={() => setHoveredPointIdx(idx)}
                        onClick={() => setHoveredPointIdx(idx)}
                      />
                    ))}
                  </svg>

                  <div className="lp-spline-axis" aria-hidden="true">
                    {activeTimeframe.points.map((pt, idx) => (
                      <span
                        key={pt.label}
                        className={
                          "lp-spline-axis-item lp-mono" +
                          (idx === activePointIdx ? " is-active" : "")
                        }
                      >
                        {pt.label}
                      </span>
                    ))}
                  </div>
                </div>

                {/* Clickable Multi-Currency Receipt Rows */}
                <div
                  className="lp-stage-table"
                  role="region"
                  aria-label="Sample multi-currency receipts"
                >
                  <div className="lp-stage-table-head">
                    <span>Vendor</span>
                    <span>Original</span>
                    <span className="is-right">In {normalizedBase}</span>
                    <span className="is-right">Status</span>
                  </div>
                  <div className="lp-stage-table-body">
                    {receiptRowsConverted.map((row) => {
                      const selected = row.id === activeReceipt.id;
                      return (
                        <button
                          key={row.id}
                          type="button"
                          className={
                            "lp-stage-row" + (selected ? " is-selected" : "")
                          }
                          aria-pressed={selected}
                          onClick={() => onSelectReceipt(row.id)}
                        >
                          <span className="lp-stage-row-vendor">
                            {row.counterparty}
                          </span>
                          <span className="lp-stage-row-ccy lp-mono">
                            {row.currency} ·{" "}
                            {formatCurrencyValue(row.amount, row.currency)}
                          </span>
                          <span className="lp-stage-row-conv lp-mono is-right">
                            → {formatCurrencyValue(row.converted, normalizedBase)}
                          </span>
                          <span
                            className={
                              "lp-stage-row-status is-right" +
                              (row.status === "Verified"
                                ? " is-verified"
                                : " is-open")
                            }
                          >
                            <span className="lp-status-dot" aria-hidden="true" />
                            {row.status}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>

              {/* Right Pane: Volume by Currency Radial Arc */}
              <div className="lp-stage-right">
                <div className="lp-radial-head">
                  <span className="lp-stage-label">Volume by currency</span>
                  <span className="lp-radial-focus lp-mono">
                    {activeReceipt.currency} selected
                  </span>
                </div>

                <div className="lp-radial-wrap">
                  <svg
                    viewBox="0 0 180 180"
                    className="lp-radial-svg"
                    role="img"
                    aria-label={`Total ledger volume ${formatCurrencyValue(activeTimeframe.volume, normalizedBase, 0)}`}
                  >
                    <defs>
                      <linearGradient
                        id="lpRadialArc"
                        x1="0%"
                        y1="0%"
                        x2="100%"
                        y2="100%"
                      >
                        <stop offset="0%" stopColor="var(--lp-arc-start)" />
                        <stop offset="100%" stopColor="var(--lp-arc-end)" />
                      </linearGradient>
                    </defs>
                    <circle
                      cx="90"
                      cy="90"
                      r={arcRadius}
                      fill="none"
                      stroke="var(--lp-arc-track)"
                      strokeWidth="12"
                    />
                    <circle
                      cx="90"
                      cy="90"
                      r={arcRadius}
                      fill="none"
                      stroke="url(#lpRadialArc)"
                      strokeWidth="12"
                      strokeLinecap="round"
                      strokeDasharray={arcCircumference}
                      strokeDashoffset={arcDashOffset}
                      transform="rotate(-90 90 90)"
                      className="lp-radial-progress"
                    />
                  </svg>
                  <div className="lp-radial-center">
                    <strong className="lp-radial-total">
                      {formatCurrencyValue(
                        activeTimeframe.volume,
                        normalizedBase,
                        0,
                      )}
                    </strong>
                    <span className="lp-radial-caption">Total volume</span>
                  </div>
                </div>

                <div className="lp-radial-breakdown">
                  {receiptRowsConverted.map((item) => {
                    const active = item.id === activeReceipt.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        className={
                          "lp-radial-row" + (active ? " is-active" : "")
                        }
                        onClick={() => onSelectReceipt(item.id)}
                      >
                        <span className="lp-radial-ccy">
                          <span className="lp-radial-dot" aria-hidden="true" />
                          <span className="lp-mono">{item.currency}</span>
                          <span className="lp-radial-vendor-short">
                            {item.counterparty.split(" ")[0]}
                          </span>
                        </span>
                        <span className="lp-radial-pct lp-mono">
                          {item.sharePct}%
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>

            {/* Layer 2: Two Floating 3D Depth Badges (desktop >= 1120px) */}
            <div className="lp-float-badge is-fx" aria-hidden="true">
              <span className="lp-float-dot" />
              <span className="lp-mono">
                1 {activeReceipt.currency} ={" "}
                {formatCurrencyValue(receiptUnitRate, normalizedBase, 2)}{" "}
                {normalizedBase} · Reference FX
              </span>
            </div>

            <div className="lp-float-badge is-citation" aria-hidden="true">
              <svg
                width="14"
                height="14"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.2"
                strokeLinecap="round"
                strokeLinejoin="round"
                className="lp-float-check"
              >
                <path d="M20 6 9 17l-5-5" />
              </svg>
              <span className="lp-mono">
                {activeReceipt.shortFile} ·{" "}
                {activeReceipt.status === "Verified"
                  ? "Approved entry"
                  : "Pending review"}
              </span>
            </div>
          </div>
        </div>

        {/* Stack Strip anchored along the moss floor */}
        <ul className="lp-engine-strip" aria-label="Core stack">
          <li>PostgreSQL 17 + pgvector</li>
          <li>Local Ollama or Cloud AI</li>
          <li>34 currencies to {normalizedBase}</li>
          <li>PDF, PNG, JPG, DOCX, TXT</li>
          <li>Private S3 storage</li>
        </ul>
      </div>
    </section>
  );
}

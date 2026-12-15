"use client";

export function OpticalMoney({ value }: { value: string }) {
  const match = value.match(/^(.+?)(\.\d{2})(\s*[A-Z]{3})?$/);
  if (!match) return <>{value}</>;
  return (
    <>
      {match[1]}
      <span className="kpi-figure-cents">{match[2]}</span>
      {match[3] ?? ""}
    </>
  );
}

export function CopilotAvatarIcon({ size = 20 }: { size?: number }) {
  return (
    <img
      src="/ai-copilot-icon.png"
      alt=""
      aria-hidden="true"
      className="copilot-avatar-img"
      width={size}
      height={size}
    />
  );
}

export function CollapseChevron({ size = 16 }: { size?: number }) {
  return (
    <svg
      className="panel-collapse-chevron"
      width={size}
      height={size}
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
  );
}

export function SkeletonKpiDeck() {
  return (
    <>
      <div
        className="kpi-card is-hero skeleton-card"
        role="status"
        aria-label="Loading monthly totals"
      >
        <span className="sr-only">Loading monthly totals…</span>
        <div className="kpi-card-top">
          <span className="skeleton is-hero-tone skel-kpi-label" />
          <span className="skeleton is-hero-tone skel-kpi-pill" />
        </div>
        <span className="skeleton is-hero-tone skel-kpi-hero-val" />
        <span className="skeleton is-hero-tone skel-kpi-track" />
        <span className="skeleton is-hero-tone skel-kpi-caption" />
      </div>
      {[0, 1, 2].map((idx) => (
        <div key={idx} className="kpi-card skeleton-card" aria-hidden="true">
          <div className="kpi-card-top">
            <span className="skeleton skel-kpi-label" />
            <span className="skeleton skel-kpi-icon" />
          </div>
          <span className="skeleton skel-kpi-val" />
          <span className="skeleton skel-kpi-caption" />
        </div>
      ))}
    </>
  );
}

export function SkeletonAnalytics() {
  return (
    <section
      className="card analytics-card skeleton-card"
      role="status"
      aria-label="Loading analytics"
    >
      <span className="sr-only">Loading financial analytics…</span>
      <div className="analytics-card-head">
        <div className="analytics-title-group">
          <span className="skeleton skel-heading" />
          <span className="skeleton skel-pill" />
        </div>
        <span className="skeleton skel-toggle" />
      </div>
      <div className="analytics-insights-strip" aria-hidden="true">
        {[0, 1, 2, 3].map((idx) => (
          <div key={idx} className="analytics-insight-pill">
            <span className="skeleton skel-line-xs" />
            <span className="skeleton skel-line-md" />
          </div>
        ))}
      </div>
      <div className="skel-chart-stage" aria-hidden="true">
        {[46, 78, 62, 92, 54, 70, 84].map((h, idx) => (
          <span key={idx} className="skeleton skel-chart-bar" style={{ height: `${h}%` }} />
        ))}
      </div>
    </section>
  );
}

export function SkeletonBudgets() {
  return (
    <section
      className="card budget-card skeleton-card"
      role="status"
      aria-label="Loading category budgets"
    >
      <span className="sr-only">Loading category budgets…</span>
      <div className="card-head budget-card-head">
        <div className="card-title-group">
          <span className="skeleton skel-heading" />
          <span className="skeleton skel-pill" />
        </div>
        <span className="skeleton skel-btn-sm" />
      </div>
      <div className="budget-list" aria-hidden="true">
        {[82, 60, 44].map((pct, idx) => (
          <div key={idx} className="skel-budget-row">
            <div className="skel-budget-top">
              <div className="skel-budget-ident">
                <span className="skeleton skel-avatar-sm" />
                <div className="skel-budget-lines">
                  <span className="skeleton skel-line-md" />
                  <span className="skeleton skel-line-xs" />
                </div>
              </div>
              <span className="skeleton skel-cat-amt" />
            </div>
            <span className="skeleton skel-track" style={{ width: pct + "%" }} />
          </div>
        ))}
      </div>
    </section>
  );
}

export function SkeletonEntriesTable({ rows = 5 }: { rows?: number }) {
  return (
    <div className="skel-table" role="status" aria-label="Loading entries">
      <span className="sr-only">Loading approved entries…</span>
      {Array.from({ length: rows }, (_, idx) => (
        <div key={idx} className="skel-table-row" aria-hidden="true">
          <div className="skel-table-main">
            <span className="skeleton skel-avatar" />
            <div className="skel-table-copy">
              <span className="skeleton skel-line-lg" />
              <span className="skeleton skel-line-sm" />
            </div>
          </div>
          <span className="skeleton skel-chip skel-hide-sm" />
          <span className="skeleton skel-date skel-hide-sm" />
          <span className="skeleton skel-status skel-hide-sm" />
          <span className="skeleton skel-amount" />
        </div>
      ))}
    </div>
  );
}

export function SkeletonDocsList() {
  return (
    <div className="skel-doc-list" role="status" aria-label="Loading uploaded files">
      <span className="sr-only">Loading uploaded files…</span>
      {[0, 1, 2].map((idx) => (
        <div key={idx} className="skel-doc-row" aria-hidden="true">
          <div className="skel-doc-main">
            <div className="skel-doc-title">
              <span className="skeleton skel-badge-sm" />
              <span className="skeleton skel-line-lg" />
            </div>
            <div className="skel-doc-meta">
              <span className="skeleton skel-status" />
              <span className="skeleton skel-line-sm" />
            </div>
          </div>
          <span className="skeleton skel-btn-sm" />
        </div>
      ))}
    </div>
  );
}

"use client";

import Image from "next/image";
import { useMemo, useState } from "react";
import {
  FxConverter,
  convertAmountClient,
  formatCurrencyValue,
} from "../fx-converter";
import {
  BASELINE_MONTHLY_INFLOW,
  BASELINE_OTHER_EXPENSES,
  PIPELINE_STEPS,
  SAMPLE_RECEIPTS,
  SWITCHBOARD_SAMPLE,
  VERIFICATION_STAGES,
  type LandingArtworks,
  type ReferenceCorridorItem,
  type SampleReceipt,
  type SwitchboardState,
} from "./data";
import { DiagonalArrowIcon } from "./hero-section";

export type LandingChaptersProps = {
  artworks: LandingArtworks;
  normalizedBase: string;
  rates?: Record<string, number>;
  hasActiveSession: boolean;
  activeUser?: { id: string; email: string; name: string; is_guest: boolean } | null;
  demoBusy: boolean;
  demoFilesLabel: string;
  demoFilesShortLabel: string;
  activeReceipt: SampleReceipt;
  convertedReceiptValue: number;
  receiptUnitRate: number;
  referenceCorridors: readonly ReferenceCorridorItem[];
  onSelectReceipt: (id: string) => void;
  onTryDemo: () => Promise<void> | void;
  onOpenAuth: (mode: "login" | "signup") => void;
  onOpenDashboard?: () => void;
};

export function LandingChapters({
  artworks,
  normalizedBase,
  rates,
  hasActiveSession,
  activeUser = null,
  demoBusy,
  demoFilesLabel,
  demoFilesShortLabel,
  activeReceipt,
  convertedReceiptValue,
  receiptUnitRate,
  referenceCorridors,
  onSelectReceipt,
  onTryDemo,
  onOpenAuth,
  onOpenDashboard,
}: LandingChaptersProps) {
  const [activeStageId, setActiveStageId] = useState<string>(
    VERIFICATION_STAGES[3].id,
  );
  const [switchboardState, setSwitchboardState] =
    useState<SwitchboardState>("pending");
  const [draftAmountEur, setDraftAmountEur] = useState<string>(
    SWITCHBOARD_SAMPLE.defaultAmountEur,
  );
  const [draftCategory, setDraftCategory] = useState<string>(
    SWITCHBOARD_SAMPLE.defaultCategory,
  );

  const activeStage = useMemo(
    () =>
      VERIFICATION_STAGES.find((s) => s.id === activeStageId) ??
      VERIFICATION_STAGES[3],
    [activeStageId],
  );

  const projectedMonthlyExpenses =
    BASELINE_OTHER_EXPENSES + convertedReceiptValue;
  const projectedNetCash = BASELINE_MONTHLY_INFLOW - projectedMonthlyExpenses;

  const parsedCopilotEur = useMemo(() => {
    const num = Number(draftAmountEur.replace(/,/g, "").trim());
    return Number.isFinite(num) && num >= 0 ? num : 240;
  }, [draftAmountEur]);

  const copilotBaseValue = useMemo(
    () => convertAmountClient(parsedCopilotEur, "EUR", normalizedBase, rates),
    [parsedCopilotEur, normalizedBase, rates],
  );

  return (
    <>
      {/* Chapter 2: Architectural Pipeline Split (#pipeline) */}
      <section
        id="pipeline"
        className="lp-section lp-band-border"
        aria-labelledby="lp-pipeline-heading"
      >
        <div className="lp-container lp-pipeline-grid">
          <div className="lp-pipeline-intro">
            <h2 id="lp-pipeline-heading" className="lp-twotone-heading">
              <span className="lp-tone-muted">How each receipt enters your books. </span>
              <span className="lp-tone-bright">
                Nothing saves until you confirm it.
              </span>
            </h2>
            <p className="lp-section-lead">
              Upload a file and Budget Ledger pulls out the fields into a
              draft with the reference exchange rate. Your monthly totals change
              only after you approve it.
            </p>

            <dl className="lp-pipeline-stats">
              <div className="lp-pipeline-stat">
                <dt className="lp-stat-figure">34</dt>
                <dd>Currencies converted into {normalizedBase}</dd>
              </div>
              <div className="lp-pipeline-stat">
                <dt className="lp-stat-figure">0</dt>
                <dd>Silent writes before your approval</dd>
              </div>
            </dl>
          </div>

          <ol className="lp-pipeline-steps">
            {PIPELINE_STEPS.map((step) => (
              <li key={step.name} className="lp-pipeline-step">
                <div className="lp-step-head">
                  <h3 className="lp-step-title">{step.name}</h3>
                  <span className="lp-moss-tag lp-mono">{step.tag}</span>
                </div>
                <p className="lp-step-desc">{step.desc}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      {/* Chapter 3: 4-Column Architectural Bento */}
      <section
        className="lp-section lp-section-tinted lp-band-border"
        aria-labelledby="lp-bento-heading"
      >
        <div className="lp-container">
          <div className="lp-centered-head">
            <h2 id="lp-bento-heading" className="lp-twotone-heading is-center">
              <span className="lp-tone-muted">Totals you can check </span>
              <span className="lp-tone-bright">
                down to the original receipt.
              </span>
            </h2>
            <p className="lp-section-lead is-center">
              Ask about any month or vendor and open the source file behind
              any number.
            </p>
          </div>

          <div className="lp-bento-grid">
            {/* Cell 1: Mini Live Cash-Flow Spline */}
            <div className="lp-bento-cell is-tint-apricot">
              <div className="lp-bento-visual lp-bento-mini-chart">
                <div className="lp-bento-pill-float lp-mono">
                  {formatCurrencyValue(4820, normalizedBase, 0)}
                </div>
                <svg
                  viewBox="0 0 220 96"
                  className="lp-mini-spline-svg"
                  aria-hidden="true"
                >
                  <defs>
                    <linearGradient
                      id="lpMiniSplineFill"
                      x1="0"
                      y1="0"
                      x2="0"
                      y2="1"
                    >
                      <stop
                        offset="0%"
                        stopColor="var(--lp-chart-fill-start)"
                        stopOpacity="0.22"
                      />
                      <stop
                        offset="100%"
                        stopColor="var(--lp-chart-fill-end)"
                        stopOpacity="0"
                      />
                    </linearGradient>
                  </defs>
                  <path
                    d="M 8 80 C 42 74, 58 62, 86 64 C 118 66, 134 40, 162 28 C 184 20, 198 18, 212 12 L 212 92 L 8 92 Z"
                    fill="url(#lpMiniSplineFill)"
                  />
                  <path
                    d="M 8 80 C 42 74, 58 62, 86 64 C 118 66, 134 40, 162 28 C 184 20, 198 18, 212 12"
                    fill="none"
                    stroke="var(--lp-chart-stroke)"
                    strokeWidth="1.9"
                    strokeLinecap="round"
                  />
                  <line
                    x1="162"
                    y1="28"
                    x2="162"
                    y2="92"
                    stroke="var(--lp-chart-crosshair)"
                    strokeWidth="1.1"
                    strokeDasharray="3 3"
                  />
                  <circle
                    cx="162"
                    cy="28"
                    r="3.5"
                    className="lp-spline-dot-core"
                  />
                </svg>
              </div>
              <div className="lp-bento-copy">
                <h3 className="lp-bento-title">Clear monthly cash flow</h3>
                <p className="lp-bento-desc">
                  Compare income and spending in {normalizedBase} for any
                  month or custom date range.
                </p>
              </div>
            </div>

            {/* Cell 2: Minimalist Mobile Device Frame */}
            <div className="lp-bento-cell is-tint-rose">
              <div className="lp-bento-visual lp-bento-device-wrap">
                <div className="lp-device-frame" aria-hidden="true">
                  <div className="lp-device-notch" />
                  <div className="lp-device-metric">34</div>
                  <div className="lp-device-sub">Currencies</div>
                  <div className="lp-device-rule" />
                  <div className="lp-device-small lp-mono">
                    Reviewed first
                  </div>
                </div>
              </div>
              <div className="lp-bento-copy">
                <h3 className="lp-bento-title">Nothing saves silently</h3>
                <p className="lp-bento-desc">
                  Every uploaded invoice starts as a draft so you can fix a
                  field or discard it before saving.
                </p>
              </div>
            </div>

            {/* Cell 3: Full-bleed Stippled Currency Globe */}
            <div className="lp-bento-cell is-tint-glacier">
              <div className="lp-bento-visual lp-bento-globe-wrap lp-bento-globe-frame">
                <Image
                  src={artworks.currencyGlobeDark}
                  alt={`Monochrome stippled globe showing currency routes into ${normalizedBase}`}
                  width={960}
                  height={640}
                  unoptimized
                  loading="lazy"
                  className="lp-bento-globe-img lp-globe-img is-dark"
                />
                <Image
                  src={artworks.currencyGlobeLight}
                  alt={`Monochrome stippled globe showing currency routes into ${normalizedBase}`}
                  width={960}
                  height={640}
                  unoptimized
                  loading="lazy"
                  className="lp-bento-globe-img lp-globe-img is-light"
                />
              </div>
              <div className="lp-bento-copy">
                <h3 className="lp-bento-title">34 currencies in one place</h3>
                <p className="lp-bento-desc">
                  Track bills in EUR, GBP, GEL, CHF, JPY, and 29 more
                  currencies, all converted to {normalizedBase}.
                </p>
              </div>
            </div>

            {/* Cell 4: Clean Interactive Workspace Access Preview */}
            <div className="lp-bento-cell is-tint-sage">
              <div className="lp-bento-visual lp-bento-auth-preview">
                <div className="lp-access-row">
                  <span className="lp-access-name">Guest Demo</span>
                  <span className="lp-access-meta lp-mono">{demoFilesShortLabel}</span>
                </div>
                <div className="lp-access-row">
                  <span className="lp-access-name">Personal Account</span>
                  <span className="lp-access-meta lp-mono">Starts empty</span>
                </div>
                <div className="lp-access-btns">
                  <button
                    type="button"
                    className="lp-btn-secondary lp-btn-sm"
                    onClick={() => onOpenAuth("login")}
                  >
                    Sign in
                  </button>
                  <button
                    type="button"
                    className="lp-btn-primary lp-btn-sm"
                    onClick={() => onOpenAuth("signup")}
                  >
                    Sign up
                  </button>
                </div>
              </div>
              <div className="lp-bento-copy">
                <h3 className="lp-bento-title">Demo or blank ledger</h3>
                <p className="lp-bento-desc">
                  Browse the sample ledger in one click, or open an empty
                  private account for your own files.
                </p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Chapter 4: Metallic Artifact & Switchboard Inspector (#copilot) */}
      <section
        id="copilot"
        className="lp-section lp-band-border"
        aria-labelledby="lp-copilot-heading"
      >
        <div className="lp-container lp-copilot-grid">
          <div className="lp-copilot-left">
            <h2 id="lp-copilot-heading" className="lp-twotone-heading">
              <span className="lp-tone-muted">Check every receipt </span>
              <span className="lp-tone-bright">before it hits your ledger.</span>
            </h2>
            <p className="lp-section-lead">
              Drop an invoice into AI Copilot to review the draft right in the
              chat. Fix an amount, change the category, or discard it before
              saving.
            </p>

            {/* Interactive Switchboard Confirmation Block */}
            <div
              className={
                "lp-switchboard-plate" +
                (switchboardState === "saved"
                  ? " is-saved"
                  : switchboardState === "rejected"
                    ? " is-rejected"
                    : "")
              }
            >
              <div className="lp-switchboard-head">
                <div className="lp-copilot-id">
                  <span className="lp-sb-icon">
                    <img
                      src="/ai-copilot-icon.png"
                      alt="Budget Ledger AI Copilot"
                      width={36}
                      height={36}
                      className="lp-copilot-avatar"
                    />
                  </span>
                  <div>
                    <p className="lp-copilot-name">AI Copilot</p>
                    <p className="lp-copilot-sub">
                      {SWITCHBOARD_SAMPLE.filename} · Draft review
                    </p>
                  </div>
                </div>
                <span
                  className={
                    "lp-switch-status lp-mono" +
                    (switchboardState === "saved"
                      ? " is-saved"
                      : switchboardState === "rejected"
                        ? " is-rejected"
                        : "")
                  }
                >
                  {switchboardState === "saved"
                    ? "Saved to ledger"
                    : switchboardState === "rejected"
                      ? "Rejected"
                      : switchboardState === "editing"
                        ? "Editing draft"
                        : "Waiting for review"}
                </span>
              </div>

              <div className="lp-switchboard-body" aria-live="polite">
                <div className="lp-switchboard-summary">
                  <div>
                    <p className="lp-switch-vendor">{SWITCHBOARD_SAMPLE.vendor}</p>
                    <p className="lp-switch-ref lp-mono">
                      {SWITCHBOARD_SAMPLE.reference} · Sample draft · {draftCategory}
                    </p>
                  </div>
                  <div className="lp-switch-amounts">
                    <span className="lp-mono lp-switch-orig">
                      {formatCurrencyValue(parsedCopilotEur, "EUR")} EUR
                    </span>
                    <span className="lp-mono lp-switch-conv">
                      ≈ {formatCurrencyValue(copilotBaseValue, normalizedBase)}{" "}
                      {normalizedBase}
                    </span>
                  </div>
                </div>

                {switchboardState === "editing" && (
                  <div className="lp-switch-edit-row">
                    <label className="lp-mini-field">
                      <span>Amount (EUR)</span>
                      <input
                        id="lp-demo-amount"
                        name="demo-amount"
                        type="text"
                        inputMode="decimal"
                        value={draftAmountEur}
                        onChange={(e) => {
                          if (/^[0-9.,\s]*$/.test(e.target.value)) {
                            setDraftAmountEur(e.target.value);
                          }
                        }}
                        className="lp-mini-input lp-mono"
                      />
                    </label>
                    <label className="lp-mini-field">
                      <span>Category</span>
                      <input
                        id="lp-demo-category"
                        name="demo-category"
                        type="text"
                        value={draftCategory}
                        onChange={(e) => setDraftCategory(e.target.value)}
                        className="lp-mini-input"
                      />
                    </label>
                  </div>
                )}

                <div className="lp-switch-actions">
                  {switchboardState === "saved" ||
                  switchboardState === "rejected" ? (
                    <button
                      type="button"
                      className="lp-btn-secondary lp-btn-sm"
                      onClick={() => setSwitchboardState("pending")}
                    >
                      Reset preview
                    </button>
                  ) : (
                    <>
                      <button
                        type="button"
                        className="lp-btn-primary lp-btn-sm"
                        onClick={() => {
                          setSwitchboardState("saved");
                          setActiveStageId("ledger");
                        }}
                      >
                        Confirm &amp; Save
                      </button>
                      <button
                        type="button"
                        className="lp-btn-secondary lp-btn-sm"
                        onClick={() => {
                          setSwitchboardState((prev) =>
                            prev === "editing" ? "pending" : "editing",
                          );
                          setActiveStageId("draft");
                        }}
                      >
                        {switchboardState === "editing"
                          ? "Done editing"
                          : "Edit draft"}
                      </button>
                      <button
                        type="button"
                        className="lp-btn-danger-ghost lp-btn-sm"
                        onClick={() => setSwitchboardState("rejected")}
                      >
                        Reject
                      </button>
                    </>
                  )}
                </div>
              </div>

              <div className="lp-citation-foot">
                <span className="lp-citation-meta">
                  {SWITCHBOARD_SAMPLE.citationSource}
                </span>
                <blockquote className="lp-citation-quote lp-mono">
                  {SWITCHBOARD_SAMPLE.citationQuote}
                </blockquote>
              </div>
            </div>
          </div>

          {/* Right Inspection Plate: Archival Receipt Audit + 4 Clickable Verification Steps */}
          <div className="lp-artifact-plate">
            <div className="lp-artifact-head">
              <span className="lp-stage-label">Receipt audit trail</span>
              <span className="lp-moss-tag lp-mono">SHA-256 · PostgreSQL</span>
            </div>

            <div className="lp-titanium-frame">
              <Image
                src={artworks.receiptAuditDark}
                alt="Folded archival receipt inspected beneath an optical loupe on dark slate"
                width={1200}
                height={800}
                unoptimized
                loading="lazy"
                className="lp-titanium-img lp-audit-img is-dark"
              />
              <Image
                src={artworks.receiptAuditLight}
                alt="Folded archival cotton-paper receipt under a crystal brass loupe on sunlit travertine"
                width={1200}
                height={800}
                unoptimized
                loading="lazy"
                className="lp-titanium-img lp-audit-img is-light"
              />
            </div>

            <ul
              className="lp-stage-checklist"
              aria-label="Receipt check stages"
            >
              {VERIFICATION_STAGES.map((stage) => {
                const isActive = stage.id === activeStageId;
                return (
                  <li key={stage.id}>
                    <button
                      type="button"
                      className={
                        "lp-check-item" + (isActive ? " is-active" : "")
                      }
                      aria-pressed={isActive}
                      onClick={() => setActiveStageId(stage.id)}
                    >
                      <span
                        className="lp-check-dot"
                        aria-hidden="true"
                      />
                      <span className="lp-check-label">{stage.label}</span>
                    </button>
                  </li>
                );
              })}
            </ul>

            <div className="lp-artifact-detail lp-mono" aria-live="polite">
              {activeStage.detail}
            </div>
          </div>
        </div>
      </section>

      {/* Chapter 5: Live Multi-Currency FX Workbench (#multi-currency) */}
      <section
        id="multi-currency"
        className="lp-section lp-section-tinted lp-band-border"
        aria-labelledby="lp-fx-heading"
      >
        <div className="lp-container lp-fx-grid">
          <div className="lp-fx-inspector">
            <div className="lp-fx-intro">
              <h2 id="lp-fx-heading" className="lp-twotone-heading">
                <span className="lp-tone-muted">Foreign invoices, </span>
                <span className="lp-tone-bright">
                  one {normalizedBase} total.
                </span>
              </h2>
              <p className="lp-section-lead">
                Vendors can bill you in euros, pounds, lari, or francs while
                your books stay in one currency. Pick a sample receipt below
                to check its conversion math.
              </p>
            </div>

            <div
              className="lp-receipt-tabs"
              role="tablist"
              aria-label="Inspect sample currency receipt"
            >
              {SAMPLE_RECEIPTS.map((sample) => {
                const selected = sample.id === activeReceipt.id;
                return (
                  <button
                    key={sample.id}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    className={
                      "lp-receipt-tab" + (selected ? " is-active" : "")
                    }
                    onClick={() => onSelectReceipt(sample.id)}
                  >
                    <span className="lp-mono">{sample.currency}</span>
                    <span>{sample.counterparty.split(" ")[0]}</span>
                  </button>
                );
              })}
            </div>

            <div
              className="lp-receipt-sheet"
              role="tabpanel"
              aria-live="polite"
            >
              <div className="lp-receipt-top">
                <div>
                  <p className="lp-receipt-vendor">
                    {activeReceipt.counterparty}
                  </p>
                  <p className="lp-receipt-file lp-mono">
                    {activeReceipt.filename} · {activeReceipt.reference}
                  </p>
                </div>
                <span className="lp-moss-tag lp-mono">
                  {activeReceipt.status}
                </span>
              </div>

              <p className="lp-receipt-note">{activeReceipt.note}</p>

              <dl className="lp-receipt-meta">
                <div>
                  <dt>Category</dt>
                  <dd>{activeReceipt.category}</dd>
                </div>
                <div>
                  <dt>Date</dt>
                  <dd className="lp-mono">{activeReceipt.issuedOn}</dd>
                </div>
                <div>
                  <dt>Exchange rate</dt>
                  <dd className="lp-mono">
                    1 {activeReceipt.currency} ={" "}
                    {formatCurrencyValue(receiptUnitRate, normalizedBase, 4)}{" "}
                    {normalizedBase}
                  </dd>
                </div>
              </dl>

              <div className="lp-receipt-conversion">
                <div className="lp-conv-well is-source">
                  <div className="lp-conv-well-head">
                    <span className="lp-conv-label">Original invoice</span>
                    <span className="lp-conv-ccy-pill lp-mono">
                      {activeReceipt.currency}
                    </span>
                  </div>
                  <strong className="lp-conv-val lp-mono">
                    {formatCurrencyValue(
                      activeReceipt.amount,
                      activeReceipt.currency,
                    )}{" "}
                    {activeReceipt.currency}
                  </strong>
                </div>

                <div className="lp-conv-bridge" aria-hidden="true">
                  <div className="lp-conv-track">
                    <span className="lp-conv-rail" />
                    <span className="lp-conv-badge">
                      <svg
                        width="16"
                        height="16"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        className="lp-conv-icon"
                      >
                        <path d="M4.5 12h14.5" />
                        <path d="m13.5 6.5 5.5 5.5-5.5 5.5" />
                        <path d="m8.5 8.5 3.5 3.5-3.5 3.5" opacity="0.45" />
                      </svg>
                    </span>
                    <span className="lp-conv-rail is-out" />
                  </div>
                  <span className="lp-conv-rate lp-mono">
                    × {receiptUnitRate.toFixed(4)}
                  </span>
                </div>

                <div className="lp-conv-well is-target">
                  <div className="lp-conv-well-head">
                    <span className="lp-conv-label">
                      Ledger total ({normalizedBase})
                    </span>
                    <span className="lp-conv-ccy-pill is-target lp-mono">
                      {normalizedBase}
                    </span>
                  </div>
                  <strong className="lp-conv-val is-accent lp-mono">
                    {formatCurrencyValue(
                      convertedReceiptValue,
                      normalizedBase,
                    )}{" "}
                    {normalizedBase}
                  </strong>
                </div>
              </div>

              <div className="lp-receipt-cashflow">
                <div>
                  <span>Sample month spend</span>
                  <strong className="lp-mono">
                    {formatCurrencyValue(
                      projectedMonthlyExpenses,
                      normalizedBase,
                    )}
                  </strong>
                </div>
                <div className="is-right">
                  <span>Projected net cash</span>
                  <strong className="lp-mono is-positive">
                    +{formatCurrencyValue(projectedNetCash, normalizedBase)}
                  </strong>
                </div>
              </div>
            </div>
          </div>

          <div className="lp-fx-workbench-col">
            <FxConverter
              baseCurrency={normalizedBase}
              rates={rates}
              initialFrom={normalizedBase === "USD" ? "EUR" : "USD"}
              initialAmount="420.00"
            />

            <div
              className="lp-fx-corridors-card"
              aria-label={`${normalizedBase} reference FX pairs`}
            >
              <div className="lp-fx-corridors-head">
                <span className="lp-stage-label">
                  Reference rates to {normalizedBase}
                </span>
                <span className="lp-moss-tag lp-mono">34 supported</span>
              </div>
              <div className="lp-fx-corridors-list">
                {referenceCorridors.map((pair) => {
                  const isSample = pair.sampleId !== null;
                  const isActive = pair.sampleId === activeReceipt.id;
                  if (isSample && pair.sampleId !== null) {
                    const targetSampleId = pair.sampleId;
                    return (
                      <button
                        key={pair.code}
                        type="button"
                        className={
                          "lp-fx-corridor-row is-interactive" +
                          (isActive ? " is-active" : "")
                        }
                        onClick={() => onSelectReceipt(targetSampleId)}
                      >
                        <span className="lp-fx-corridor-pair">
                          <span className="lp-mono lp-fx-corridor-code">
                            {pair.code}/{normalizedBase}
                          </span>
                          <span className="lp-fx-corridor-name">
                            {pair.name}
                          </span>
                        </span>
                        <span className="lp-mono lp-fx-corridor-rate">
                          {formatCurrencyValue(
                            pair.unitRate,
                            normalizedBase,
                            4,
                          )}
                        </span>
                      </button>
                    );
                  }
                  return (
                    <div key={pair.code} className="lp-fx-corridor-row">
                      <span className="lp-fx-corridor-pair">
                        <span className="lp-mono lp-fx-corridor-code">
                          {pair.code}/{normalizedBase}
                        </span>
                        <span className="lp-fx-corridor-name">
                          {pair.name}
                        </span>
                      </span>
                      <span className="lp-mono lp-fx-corridor-rate">
                        {formatCurrencyValue(pair.unitRate, normalizedBase, 4)}
                      </span>
                    </div>
                  );
                })}
              </div>
              <p className="lp-fx-corridors-foot">
                Original amounts stay intact on every saved entry;{" "}
                {normalizedBase} totals revalue on query.
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* Chapter 6: Workspace Modes Comparison (#workspaces) */}
      <section
        id="workspaces"
        className="lp-section lp-band-border"
        aria-labelledby="lp-workspaces-heading"
      >
        <div className="lp-container lp-workspace-dossier">
          <div className="lp-centered-head">
            <h2
              id="lp-workspaces-heading"
              className="lp-twotone-heading is-center"
            >
              <span className="lp-tone-muted">Two ways to start. </span>
              <span className="lp-tone-bright">Sample books or a blank slate.</span>
            </h2>
            <p className="lp-section-lead is-center">
              Explore the Guest Demo workspace in one click, or create an
              empty private account for your own receipts.
            </p>
          </div>

          <div className="lp-workspace-stack">
            <div className="lp-workspace-strip is-demo">
              <div className="lp-workspace-strip-left">
                <div className="lp-workspace-strip-title-row">
                  <h3 className="lp-workspace-strip-title">Guest Demo Workspace</h3>
                  <span className="lp-moss-tag lp-mono">1 click</span>
                </div>
                <p className="lp-workspace-strip-desc">
                  Try a sandbox ledger with multi-currency receipts, exchange
                  rates, and monthly category budgets.
                </p>
              </div>

              <ul className="lp-workspace-strip-list">
                <li>{demoFilesLabel} in PDF, PNG, JPG, DOCX, and TXT</li>
                <li>Category budgets in {normalizedBase} with spend tracking</li>
                <li>Ask questions across every sample invoice with citations</li>
                <li>Switch to a private account anytime from the sidebar</li>
              </ul>

              <div className="lp-workspace-strip-actions">
                {hasActiveSession && activeUser?.is_guest ? (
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
                ) : (
                  <button
                    type="button"
                    className="lp-btn-primary lp-btn-lg"
                    onClick={() => void onTryDemo()}
                    disabled={demoBusy}
                  >
                    <span>{demoBusy ? "Launching Guest Demo..." : "Launch Guest Demo"}</span>
                    <span className="lp-cta-arrow" aria-hidden="true">
                      <DiagonalArrowIcon size={14} />
                    </span>
                  </button>
                )}
              </div>
            </div>

            <div className="lp-workspace-strip is-personal">
              <div className="lp-workspace-strip-left">
                <div className="lp-workspace-strip-title-row">
                  <h3 className="lp-workspace-strip-title">Personal Account</h3>
                  <span className="lp-pane-tag lp-mono">Starts empty</span>
                </div>
                <p className="lp-workspace-strip-desc">
                  Start with an empty private ledger tied only to your login,
                  file storage, and budgets.
                </p>
              </div>

              <ul className="lp-workspace-strip-list">
                <li>No sample rows or test data mixed into your books</li>
                <li>Upload your own multi-currency receipts and statements</li>
                <li>Ask AI Copilot questions across your own files only</li>
                <li>Export saved ledger entries and exchange rates to CSV</li>
              </ul>

              <div className="lp-workspace-strip-actions">
                {hasActiveSession && !activeUser?.is_guest ? (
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
                ) : (
                  <>
                    <button
                      type="button"
                      className="lp-btn-secondary lp-btn-lg"
                      onClick={() => onOpenAuth("signup")}
                    >
                      Create empty workspace
                    </button>
                    <button
                      type="button"
                      className="lp-btn-ghost lp-pane-signin"
                      onClick={() => onOpenAuth("login")}
                    >
                      Already have an account? Sign in
                    </button>
                  </>
                )}
              </div>
            </div>
          </div>
        </div>
      </section>
    </>
  );
}

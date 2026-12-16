"use client";

import Link from "next/link";

import { DateRangePicker } from "../date-range-picker";
import { FxConverter } from "../fx-converter";
import { money } from "@/lib/ledger";
import { CurrencyFxIcon, SettingsNavIcon, SubscriptionNavIcon } from "../nav-icons";
import { ThemeToggle } from "../theme-toggle";
import { getViewTitle, userInitials } from "./helpers";
import { CopilotAvatarIcon } from "./primitives";
import { useAccount } from "./state/account";
import { useDocuments } from "./state/documents";
import { useOverview } from "./state/overview";
import { usePanels } from "./state/panels";
import { useWorkspaceRoute } from "./state/route";
import { useSubscriptions } from "./state/subscriptions";
import { useTaxonomy } from "./state/taxonomy";
import { useUpload } from "./state/upload";

export type CommandBarProps = {
  /** False on the full-page Copilot view, which has no dock to reopen. */
  showRightDock: boolean;
};

export function CommandBar({ showRightDock }: CommandBarProps) {
  const { view: activeView, hrefFor, navigate } = useWorkspaceRoute();
  const { taxonomy, isCustom: taxonomyIsCustom } = useTaxonomy();
  const { activeCount: activeSubscriptionsCount, data: subscriptionsData } = useSubscriptions();
  const overview = useOverview();
  const { recordedMonths } = useDocuments();
  const { triggerQuickUpload: onTriggerQuickUpload } = useUpload();
  const panels = usePanels();
  const { authUser, authBusy, onOpenAuth, switchToDemo: onSwitchToDemo, logout: onLogout } =
    useAccount();
  const {
    activePeriodLabel,
    currentOverview,
    month,
    activeCurrency,
    fxRates,
    period,
    monthValid,
    selectMonth: onSelectMonth,
    changePeriod: onChangePeriod,
  } = overview;
  const isRange = Boolean(overview.bounds?.isRange);
  const {
    fxPopoverOpen,
    fxPopoverAlign,
    fxPopoverPresence,
    fxPopoverRef,
    fxTriggerBtnRef,
    isCompactViewport,
    copilotMinimized,
    mobileAccountOpen,
    mobileAccountPresence,
    mobileAccountRef,
    setFxPopoverOpen,
    setMobileAccountOpen,
  } = panels;
  const taxonomyCount = taxonomy.length;
  const onToggleFxPopover = () => {
    setMobileAccountOpen(false);
    setFxPopoverOpen((prev) => !prev);
  };
  const onCloseFxPopover = () => setFxPopoverOpen(false);
  const onExpandCopilot = () => panels.setCopilotMinimized(false);
  const onToggleMobileAccount = () => {
    setFxPopoverOpen(false);
    setMobileAccountOpen((prev) => !prev);
  };
  const onCloseMobileAccount = () => setMobileAccountOpen(false);
  const onOpenManualDrawer = () => panels.setManualDrawerOpen(true);
  const viewTitle = getViewTitle(activeView);

  return (
    <header className="cmdbar">
      <div className="cmdbar-inner">
        <div className="cmdbar-left">
          <Link
            className="brand mobile-brand"
            href={hrefFor("overview")}
            aria-label="Budget Ledger home"
          >
            <span className="brand-mark" aria-hidden="true">
              <img
                src="/brand-logo.png"
                alt="Budget Ledger"
                className="brand-logo-img"
                width={28}
                height={28}
              />
            </span>
          </Link>

          <div className="cmdbar-heading-block">
            <div className="cmdbar-title-row">
              <h1 id="overview-heading">{viewTitle}</h1>
            </div>
            {activeView === "settings" ? (
              <p className="cmdbar-sub">
                {taxonomyCount} main categories ·{" "}
                {taxonomyIsCustom ? "Custom taxonomy" : "Default taxonomy"}
              </p>
            ) : activeView === "subscriptions" ? (
              <p className="cmdbar-sub">
                {activeSubscriptionsCount} active{" "}
                {activeSubscriptionsCount === 1 ? "plan" : "plans"}
                {subscriptionsData
                  ? ` · ${money(subscriptionsData.summary.monthly_recurring_expenses, subscriptionsData.summary.currency)}/mo`
                  : ""}
              </p>
            ) : activePeriodLabel ? (
              <div className="cmdbar-sub-row">
                <p className="cmdbar-sub">
                  {activePeriodLabel}
                  {currentOverview
                    ? ` · ${currentOverview.entries.length} ${currentOverview.entries.length === 1 ? "entry" : "entries"}`
                    : ""}
                </p>
                {isRange && (
                  <button
                    type="button"
                    className="range-reset-btn"
                    onClick={() => onSelectMonth(month)}
                    aria-label="Reset date range to full month"
                    title="Reset date range to full month"
                  >
                    Reset
                  </button>
                )}
              </div>
            ) : null}
          </div>
        </div>

        <div className="cmdbar-right">
          <div className="fx-popover-root" ref={fxPopoverRef}>
            <button
              ref={fxTriggerBtnRef}
              type="button"
              className={"fx-trigger-btn" + (fxPopoverOpen ? " is-open" : "")}
              aria-expanded={fxPopoverOpen}
              aria-haspopup="dialog"
              aria-label={`Open ${activeCurrency} currency converter`}
              onClick={onToggleFxPopover}
            >
              <CurrencyFxIcon size={16} />
              <span className="fx-trigger-code">
                {activeCurrency}
                <span className="fx-trigger-suffix"> · FX</span>
              </span>
            </button>
            {fxPopoverPresence.mounted && (
              <div
                className={
                  "fx-popover" + (fxPopoverAlign === "left" ? " is-align-left" : " is-align-right")
                }
                data-state={fxPopoverPresence.state}
                style={
                  fxPopoverPresence.state === "closing" ? { pointerEvents: "none" } : undefined
                }
                role="dialog"
                aria-label="Currency converter"
              >
                <div className="fx-popover-head">
                  <span className="fx-popover-title">Reference FX converter</span>
                  <div className="fx-popover-head-right">
                    <span className="fx-base-pill">Base · {activeCurrency}</span>
                    <button
                      type="button"
                      className="fx-popover-close"
                      aria-label="Close converter"
                      onClick={onCloseFxPopover}
                    >
                      ×
                    </button>
                  </div>
                </div>
                <FxConverter baseCurrency={activeCurrency} rates={fxRates} compact />
              </div>
            )}
          </div>

          <ThemeToggle compact />

          {!isCompactViewport && (
            <div className="cmdbar-desktop-controls">
              <DateRangePicker
                period={period}
                monthValid={monthValid}
                recordedMonths={recordedMonths}
                onChangePeriod={onChangePeriod}
              />

              <button
                className="btn btn-dark cmdbar-upload-btn"
                type="button"
                onClick={onTriggerQuickUpload}
              >
                <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                  <path
                    d="M8 3.25v9.5M3.25 8h9.5"
                    stroke="currentColor"
                    strokeWidth="1.85"
                    strokeLinecap="round"
                  />
                </svg>
                <span className="cmdbar-upload-label">Upload receipt</span>
              </button>

              {showRightDock && copilotMinimized && (
                <button
                  type="button"
                  className="copilot-launcher-pill"
                  aria-label="Open AI Copilot"
                  onClick={onExpandCopilot}
                >
                  <CopilotAvatarIcon size={20} />
                  <span>AI Copilot</span>
                </button>
              )}
            </div>
          )}

          <div className="mobile-account-root" ref={mobileAccountRef}>
            <button
              type="button"
              className={"mobile-account-trigger" + (mobileAccountOpen ? " is-open" : "")}
              aria-expanded={mobileAccountOpen}
              aria-haspopup="menu"
              aria-label="Account and workspace menu"
              onClick={onToggleMobileAccount}
            >
              {authUser ? (
                <span className="mobile-account-initials">
                  {authUser.is_guest ? "DW" : userInitials(authUser.name)}
                </span>
              ) : (
                <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                  <path
                    d="M3 5h10M3 8h10M3 11h10"
                    stroke="currentColor"
                    strokeWidth="1.6"
                    strokeLinecap="round"
                  />
                </svg>
              )}
            </button>

            {mobileAccountPresence.mounted && (
              <div
                className="mobile-account-menu"
                data-state={mobileAccountPresence.state}
                style={
                  mobileAccountPresence.state === "closing" ? { pointerEvents: "none" } : undefined
                }
                role="menu"
                aria-label="Account and workspace menu"
              >
                {authUser ? (
                  <div className="mobile-menu-header">
                    <span className="account-avatar" aria-hidden="true">
                      {authUser.is_guest ? "DW" : userInitials(authUser.name)}
                    </span>
                    <div className="mobile-menu-ident">
                      <div className="mobile-menu-name-row">
                        <span className="mobile-menu-name">
                          {authUser.is_guest ? "Demo Workspace" : authUser.name}
                        </span>
                        {authUser.is_guest && <span className="account-guest-badge">Guest</span>}
                      </div>
                      <span className="mobile-menu-sub">
                        {authUser.is_guest ? "Preloaded sample ledger" : authUser.email}
                      </span>
                    </div>
                  </div>
                ) : onOpenAuth ? (
                  <div className="mobile-menu-header">
                    <span className="account-avatar" aria-hidden="true">
                      DW
                    </span>
                    <div className="mobile-menu-ident">
                      <div className="mobile-menu-name-row">
                        <span className="mobile-menu-name">Demo Workspace</span>
                        <span className="account-guest-badge">Guest</span>
                      </div>
                      <span className="mobile-menu-sub">Sign in for a private ledger</span>
                    </div>
                  </div>
                ) : null}

                <div className="mobile-menu-actions">
                  {!authUser && onOpenAuth && (
                    <>
                      <button
                        type="button"
                        role="menuitem"
                        className="mobile-menu-btn is-primary"
                        disabled={authBusy}
                        onClick={() => {
                          onCloseMobileAccount();
                          onOpenAuth("login");
                        }}
                      >
                        Sign in
                      </button>
                      <button
                        type="button"
                        role="menuitem"
                        className="mobile-menu-btn"
                        disabled={authBusy}
                        onClick={() => {
                          onCloseMobileAccount();
                          onOpenAuth("signup");
                        }}
                      >
                        Sign up
                      </button>
                    </>
                  )}
                  {authUser?.is_guest && (
                    <button
                      type="button"
                      role="menuitem"
                      className="mobile-menu-btn is-primary"
                      disabled={authBusy}
                      onClick={() => {
                        onCloseMobileAccount();
                        onOpenAuth?.("signup");
                      }}
                    >
                      Sign up
                    </button>
                  )}
                  {authUser && !authUser.is_guest && (
                    <button
                      type="button"
                      role="menuitem"
                      className="mobile-menu-btn is-primary"
                      disabled={authBusy}
                      onClick={() => {
                        onCloseMobileAccount();
                        onSwitchToDemo();
                      }}
                    >
                      Try Demo
                    </button>
                  )}
                  <button
                    type="button"
                    role="menuitem"
                    className="mobile-menu-btn"
                    onClick={() => {
                      onCloseMobileAccount();
                      onOpenManualDrawer();
                    }}
                  >
                    Add manual entry
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className={
                      "mobile-menu-btn" + (activeView === "subscriptions" ? " is-active" : "")
                    }
                    onClick={() => {
                      onCloseMobileAccount();
                      navigate("subscriptions");
                    }}
                  >
                    <SubscriptionNavIcon size={15} />
                    <span>Subscriptions</span>
                    {activeSubscriptionsCount > 0 && (
                      <span className="mobile-menu-badge">{activeSubscriptionsCount}</span>
                    )}
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className={"mobile-menu-btn" + (activeView === "settings" ? " is-active" : "")}
                    onClick={() => {
                      onCloseMobileAccount();
                      navigate("settings");
                    }}
                  >
                    <SettingsNavIcon size={15} />
                    <span>Settings</span>
                  </button>
                  <a
                    className="mobile-menu-btn"
                    role="menuitem"
                    href="/welcome"
                    onClick={onCloseMobileAccount}
                  >
                    Landing page
                  </a>
                  {authUser && (
                    <button
                      type="button"
                      role="menuitem"
                      className="mobile-menu-btn is-danger"
                      disabled={authBusy}
                      onClick={() => {
                        onCloseMobileAccount();
                        onLogout();
                      }}
                    >
                      Log out
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </header>
  );
}

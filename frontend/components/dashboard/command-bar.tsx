"use client";

import type { RefObject } from "react";

import { DateRangePicker } from "../date-range-picker";
import { FxConverter } from "../fx-converter";
import {
  money,
  type AuthUser,
  type Overview,
  type PeriodSelection,
  type SubscriptionListResponse,
} from "@/lib/ledger";
import { CurrencyFxIcon, SettingsNavIcon, SubscriptionNavIcon } from "../nav-icons";
import { ThemeToggle } from "../theme-toggle";
import type { PresenceState } from "../use-animated-presence";
import { getViewTitle, userInitials } from "./helpers";
import { CopilotAvatarIcon } from "./primitives";
import type { WorkspaceView } from "./types";

type AnimatedPresenceValue = {
  mounted: boolean;
  state: PresenceState;
};

export type CommandBarProps = {
  activeView: WorkspaceView;
  taxonomyCount: number;
  taxonomyIsCustom: boolean;
  activeSubscriptionsCount: number;
  subscriptionsData: SubscriptionListResponse | null;
  activePeriodLabel: string;
  currentOverview: Overview | null;
  isRange: boolean;
  month: string;
  activeCurrency: string;
  fxRates?: Record<string, number>;
  fxPopoverOpen: boolean;
  fxPopoverAlign: "left" | "right";
  fxPopoverPresence: AnimatedPresenceValue;
  fxPopoverRef: RefObject<HTMLDivElement | null>;
  fxTriggerBtnRef: RefObject<HTMLButtonElement | null>;
  onToggleFxPopover: () => void;
  onCloseFxPopover: () => void;
  isCompactViewport: boolean;
  period: PeriodSelection;
  monthInput: string;
  monthValid: boolean;
  recordedMonths: string[];
  onSelectMonth: (nextMonth: string) => void;
  onChangePeriod: (nextPeriod: PeriodSelection) => void;
  onTriggerQuickUpload: () => void;
  showRightDock: boolean;
  copilotMinimized: boolean;
  onExpandCopilot: () => void;
  mobileAccountOpen: boolean;
  mobileAccountPresence: AnimatedPresenceValue;
  mobileAccountRef: RefObject<HTMLDivElement | null>;
  onToggleMobileAccount: () => void;
  onCloseMobileAccount: () => void;
  authUser: AuthUser | null;
  authBusy: boolean;
  onOpenAuth?: (mode: "login" | "signup") => void;
  onSwitchToDemo: () => void;
  onLogout: () => void;
  onOpenManualDrawer: () => void;
  onNavigate: (view: WorkspaceView) => void;
};

export function CommandBar({
  activeView,
  taxonomyCount,
  taxonomyIsCustom,
  activeSubscriptionsCount,
  subscriptionsData,
  activePeriodLabel,
  currentOverview,
  isRange,
  month,
  activeCurrency,
  fxRates,
  fxPopoverOpen,
  fxPopoverAlign,
  fxPopoverPresence,
  fxPopoverRef,
  fxTriggerBtnRef,
  onToggleFxPopover,
  onCloseFxPopover,
  isCompactViewport,
  period,
  monthInput,
  monthValid,
  recordedMonths,
  onSelectMonth,
  onChangePeriod,
  onTriggerQuickUpload,
  showRightDock,
  copilotMinimized,
  onExpandCopilot,
  mobileAccountOpen,
  mobileAccountPresence,
  mobileAccountRef,
  onToggleMobileAccount,
  onCloseMobileAccount,
  authUser,
  authBusy,
  onOpenAuth,
  onSwitchToDemo,
  onLogout,
  onOpenManualDrawer,
  onNavigate,
}: CommandBarProps) {
  const viewTitle = getViewTitle(activeView);

  return (
    <header className="cmdbar">
      <div className="cmdbar-inner">
        <div className="cmdbar-left">
          <a
            className="brand mobile-brand"
            href="/"
            aria-label="Budget Ledger home"
            onClick={(event) => {
              event.preventDefault();
              onNavigate("overview");
            }}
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
          </a>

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
                monthInput={monthInput}
                monthValid={monthValid}
                recordedMonths={recordedMonths}
                onSelectMonth={onSelectMonth}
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
                      onNavigate("subscriptions");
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
                      onNavigate("settings");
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

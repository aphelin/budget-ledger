"use client";

import {
  formatCompactTokens,
  monthLabel,
  type AuthUser,
  type PeriodSelection,
  type WorkspaceMeta,
} from "@/lib/ledger";
import {
  BudgetsNavIcon,
  DocumentsNavIcon,
  OverviewNavIcon,
  SettingsNavIcon,
  SubscriptionNavIcon,
  TransactionsNavIcon,
} from "../nav-icons";
import { getEngineInfo, userInitials } from "./helpers";
import { CopilotAvatarIcon } from "./primitives";
import type { WorkspaceView } from "./types";

export type AppSidebarProps = {
  sidebarCollapsed: boolean;
  onToggleCollapse: () => void;
  activeView: WorkspaceView;
  onNavigate: (view: WorkspaceView) => void;
  onOpenManualDrawer: () => void;
  budgetsCount: number;
  activeSubscriptionsCount: number;
  entriesCount: number;
  pendingDocsCount: number;
  totalDocsCount: number;
  taxonomyIsCustom: boolean;
  recordedMonths: string[];
  period: PeriodSelection;
  onSelectMonth: (nextMonth: string) => void;
  authUser: AuthUser | null;
  authBusy: boolean;
  onOpenAuth?: (mode: "login" | "signup") => void;
  onSwitchToDemo: () => void;
  onLogout: () => void;
  meta: WorkspaceMeta | null;
};

export function AppSidebar({
  sidebarCollapsed,
  onToggleCollapse,
  activeView,
  onNavigate,
  onOpenManualDrawer,
  budgetsCount,
  activeSubscriptionsCount,
  entriesCount,
  pendingDocsCount,
  totalDocsCount,
  taxonomyIsCustom,
  recordedMonths,
  period,
  onSelectMonth,
  authUser,
  authBusy,
  onOpenAuth,
  onSwitchToDemo,
  onLogout,
  meta,
}: AppSidebarProps) {
  const { engineLabel, engineModel, tokenUsed, tokenLimit, hasTokenMeter, tokenPct } =
    getEngineInfo(meta);

  return (
    <aside
      className={"app-sidebar" + (sidebarCollapsed ? " is-collapsed" : "")}
      aria-label="Workspace navigation"
    >
      <div className="sidebar-top">
        <div className="sidebar-brand-row">
          <a
            className="brand"
            href="/"
            title="Budget Ledger"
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
                width={36}
                height={36}
              />
            </span>
            <span className="brand-copy">
              <span className="brand-name">Budget Ledger</span>
              <span className="brand-sub">Financial workspace</span>
            </span>
          </a>

          <button
            type="button"
            className="sidebar-collapse-btn"
            aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!sidebarCollapsed}
            title={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            onClick={onToggleCollapse}
          >
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path
                d={sidebarCollapsed ? "M6 3.5L10.5 8L6 12.5" : "M10 3.5L5.5 8L10 12.5"}
                stroke="currentColor"
                strokeWidth="1.65"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </button>
        </div>

        <button
          type="button"
          className="btn btn-brand sidebar-add-btn"
          aria-label="Add manual entry"
          title="Add manual entry"
          onClick={onOpenManualDrawer}
        >
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <path
              d="M8 3.25v9.5M3.25 8h9.5"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
            />
          </svg>
          <span className="sidebar-label">Add manual entry</span>
        </button>

        <div className="sidebar-scroll">
          <nav className="side-nav" aria-label="Primary views">
            <button
              type="button"
              className={"side-nav-item" + (activeView === "overview" ? " is-active" : "")}
              aria-current={activeView === "overview" ? "page" : undefined}
              title="Overview"
              onClick={() => onNavigate("overview")}
            >
              <OverviewNavIcon size={18} />
              <span className="sidebar-label">Overview</span>
            </button>

            <button
              type="button"
              className={"side-nav-item" + (activeView === "budgets" ? " is-active" : "")}
              aria-current={activeView === "budgets" ? "page" : undefined}
              title="Budgets"
              onClick={() => onNavigate("budgets")}
            >
              <BudgetsNavIcon size={18} />
              <span className="sidebar-label">Budgets</span>
              {budgetsCount > 0 && <span className="side-badge">{budgetsCount}</span>}
            </button>

            <button
              type="button"
              className={"side-nav-item" + (activeView === "subscriptions" ? " is-active" : "")}
              aria-current={activeView === "subscriptions" ? "page" : undefined}
              title="Subscriptions"
              onClick={() => onNavigate("subscriptions")}
            >
              <SubscriptionNavIcon size={18} />
              <span className="sidebar-label">Subscriptions</span>
              {activeSubscriptionsCount > 0 && (
                <span className="side-badge">{activeSubscriptionsCount}</span>
              )}
            </button>

            <button
              type="button"
              className={"side-nav-item" + (activeView === "transactions" ? " is-active" : "")}
              aria-current={activeView === "transactions" ? "page" : undefined}
              title="Transactions"
              onClick={() => onNavigate("transactions")}
            >
              <TransactionsNavIcon size={18} />
              <span className="sidebar-label">Transactions</span>
              <span className="side-badge">{entriesCount}</span>
            </button>

            <button
              type="button"
              className={"side-nav-item" + (activeView === "documents" ? " is-active" : "")}
              aria-current={activeView === "documents" ? "page" : undefined}
              title="Documents"
              onClick={() => onNavigate("documents")}
            >
              <DocumentsNavIcon size={18} />
              <span className="sidebar-label">Documents</span>
              {pendingDocsCount > 0 ? (
                <span className="side-badge is-pending">{pendingDocsCount}</span>
              ) : (
                <span className="side-badge">{totalDocsCount}</span>
              )}
            </button>

            <button
              type="button"
              className={"side-nav-item" + (activeView === "copilot" ? " is-active" : "")}
              aria-current={activeView === "copilot" ? "page" : undefined}
              title="AI Copilot"
              onClick={() => onNavigate("copilot")}
            >
              <CopilotAvatarIcon size={20} />
              <span className="sidebar-label">AI Copilot</span>
              <span className="side-badge is-mint">RAG</span>
            </button>

            <button
              type="button"
              className={"side-nav-item" + (activeView === "settings" ? " is-active" : "")}
              aria-current={activeView === "settings" ? "page" : undefined}
              title="Settings"
              onClick={() => onNavigate("settings")}
            >
              <SettingsNavIcon size={18} />
              <span className="sidebar-label">Settings</span>
              {taxonomyIsCustom && <span className="side-badge is-mint">Custom</span>}
            </button>
          </nav>

          {recordedMonths.length > 0 && !sidebarCollapsed && (
            <div className="side-periods">
              <p className="side-section-label">Recorded periods</p>
              <div className="side-period-list">
                {recordedMonths.slice(0, 5).map((item) => {
                  const isActive = period.mode === "month" && period.month === item;
                  return (
                    <button
                      key={item}
                      type="button"
                      className={"side-period-btn" + (isActive ? " is-active" : "")}
                      aria-pressed={isActive}
                      onClick={() => onSelectMonth(item)}
                    >
                      <span className="side-period-dot" aria-hidden="true" />
                      <span>{monthLabel(item)}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="sidebar-foot">
        {authUser ? (
          <div
            className={"sidebar-account" + (authUser.is_guest ? " is-guest" : "")}
            title={
              authUser.is_guest
                ? "Demo Workspace (Guest)"
                : `${authUser.name} (${authUser.email})`
            }
          >
            <div className="sidebar-account-head">
              <span className="account-avatar" aria-hidden="true">
                {authUser.is_guest ? "DW" : userInitials(authUser.name)}
              </span>
              <div className="sidebar-account-copy">
                <div className="sidebar-account-name-row">
                  <span className="sidebar-account-name">
                    {authUser.is_guest ? "Demo Workspace" : authUser.name}
                  </span>
                  {authUser.is_guest && <span className="account-guest-badge">Guest</span>}
                </div>
                <span className="sidebar-account-sub">
                  {authUser.is_guest ? "Preloaded sample ledger" : authUser.email}
                </span>
              </div>
            </div>
            {!sidebarCollapsed && (
              <div className="sidebar-account-actions">
                {authUser.is_guest ? (
                  <button
                    type="button"
                    className="account-action-btn is-primary"
                    disabled={authBusy}
                    onClick={() => onOpenAuth?.("signup")}
                  >
                    Sign up
                  </button>
                ) : (
                  <button
                    type="button"
                    className="account-action-btn is-primary"
                    disabled={authBusy}
                    onClick={onSwitchToDemo}
                  >
                    Try Demo
                  </button>
                )}
                <button
                  type="button"
                  className="account-action-btn"
                  disabled={authBusy}
                  onClick={onLogout}
                >
                  Log out
                </button>
              </div>
            )}
          </div>
        ) : onOpenAuth ? (
          <div
            className="sidebar-account is-guest"
            title="Demo Workspace (Sign in to switch accounts)"
          >
            <div className="sidebar-account-head">
              <span className="account-avatar" aria-hidden="true">
                DW
              </span>
              <div className="sidebar-account-copy">
                <div className="sidebar-account-name-row">
                  <span className="sidebar-account-name">Demo Workspace</span>
                  <span className="account-guest-badge">Guest</span>
                </div>
                <span className="sidebar-account-sub">Sign in for a private ledger</span>
              </div>
            </div>
            {!sidebarCollapsed && (
              <div className="sidebar-account-actions">
                <button
                  type="button"
                  className="account-action-btn is-primary"
                  disabled={authBusy}
                  onClick={() => onOpenAuth("login")}
                >
                  Sign in
                </button>
                <button
                  type="button"
                  className="account-action-btn"
                  disabled={authBusy}
                  onClick={() => onOpenAuth("signup")}
                >
                  Sign up
                </button>
              </div>
            )}
          </div>
        ) : null}

        <div
          className={"sidebar-engine" + (meta?.provider === "cerebras" ? " is-cloud" : "")}
          title={
            hasTokenMeter && tokenUsed !== null && tokenLimit !== null
              ? `${engineLabel} (${engineModel}): ${tokenUsed.toLocaleString()} of ${tokenLimit.toLocaleString()} tokens used (${tokenPct}%)`
              : `${engineLabel} · ${engineModel}`
          }
        >
          <div className="sidebar-engine-row">
            <span
              className={"status-dot" + (meta?.provider === "cerebras" ? " is-cloud" : "")}
              aria-hidden="true"
            />
            <div className="sidebar-engine-text">
              <span className="sidebar-engine-title">{engineLabel}</span>
              <span className="sidebar-engine-sub">{engineModel}</span>
            </div>
          </div>
          {hasTokenMeter && tokenUsed !== null && tokenLimit !== null && !sidebarCollapsed && (
            <div className="engine-token-meter">
              <div className="engine-token-meta">
                <span>Tokens</span>
                <span className="engine-token-val">
                  {formatCompactTokens(tokenUsed)} / {formatCompactTokens(tokenLimit)}
                </span>
              </div>
              <div
                className="engine-token-track"
                role="progressbar"
                aria-label="Cerebras token usage"
                aria-valuenow={tokenPct}
                aria-valuemin={0}
                aria-valuemax={100}
              >
                <span
                  className={
                    "engine-token-fill" +
                    (tokenPct >= 85 ? " is-over" : tokenPct >= 65 ? " is-warn" : "")
                  }
                  style={{ width: `${Math.max(tokenUsed > 0 ? 3 : 0, tokenPct)}%` }}
                />
              </div>
            </div>
          )}
        </div>

        {!sidebarCollapsed && (
          <a className="sidebar-landing-link" href="/welcome">
            Landing page →
          </a>
        )}
      </div>
    </aside>
  );
}

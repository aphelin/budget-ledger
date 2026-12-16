"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { formatCompactTokens, monthLabel } from "@/lib/ledger";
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
import { useAccount } from "./state/account";
import { useBudgets } from "./state/budgets";
import { useDocuments } from "./state/documents";
import { useOverview } from "./state/overview";
import { usePanels } from "./state/panels";
import { useWorkspaceRoute } from "./state/route";
import { useSubscriptions } from "./state/subscriptions";
import { useTaxonomy } from "./state/taxonomy";
import type { WorkspaceView } from "./types";

function SideNavLink({
  view,
  title,
  children,
}: {
  view: WorkspaceView;
  title: string;
  children: ReactNode;
}) {
  const { view: activeView, hrefFor } = useWorkspaceRoute();
  const isActive = activeView === view;
  return (
    <Link
      href={hrefFor(view)}
      className={"side-nav-item" + (isActive ? " is-active" : "")}
      aria-current={isActive ? "page" : undefined}
      title={title}
    >
      {children}
    </Link>
  );
}

export function AppSidebar() {
  const { hrefFor } = useWorkspaceRoute();
  const { sidebarCollapsed, setSidebarCollapsed, setManualDrawerOpen } = usePanels();
  const { budgets } = useBudgets();
  const { activeCount: activeSubscriptionsCount } = useSubscriptions();
  const { currentOverview, period, selectMonth: onSelectMonth, meta } = useOverview();
  const { pendingDocs, documents, recordedMonths } = useDocuments();
  const { isCustom: taxonomyIsCustom } = useTaxonomy();
  const { authUser, authBusy, onOpenAuth, switchToDemo: onSwitchToDemo, logout: onLogout } =
    useAccount();
  const budgetsCount = budgets?.length ?? 0;
  const entriesCount = currentOverview?.entries.length ?? 0;
  const pendingDocsCount = pendingDocs.length;
  const totalDocsCount = documents?.length ?? 0;
  const { engineLabel, engineModel, tokenUsed, tokenLimit, hasTokenMeter, tokenPct } =
    getEngineInfo(meta);

  return (
    <aside
      className={"app-sidebar" + (sidebarCollapsed ? " is-collapsed" : "")}
      aria-label="Workspace navigation"
    >
      <div className="sidebar-top">
        <div className="sidebar-brand-row">
          <Link className="brand" href={hrefFor("overview")} title="Budget Ledger">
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
          </Link>

          <button
            type="button"
            className="sidebar-collapse-btn"
            aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!sidebarCollapsed}
            title={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            onClick={() => setSidebarCollapsed((prev) => !prev)}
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
          onClick={() => setManualDrawerOpen(true)}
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
            <SideNavLink view="overview" title="Overview">
              <OverviewNavIcon size={18} />
              <span className="sidebar-label">Overview</span>
            </SideNavLink>

            <SideNavLink view="budgets" title="Budgets">
              <BudgetsNavIcon size={18} />
              <span className="sidebar-label">Budgets</span>
              {budgetsCount > 0 && <span className="side-badge">{budgetsCount}</span>}
            </SideNavLink>

            <SideNavLink view="subscriptions" title="Subscriptions">
              <SubscriptionNavIcon size={18} />
              <span className="sidebar-label">Subscriptions</span>
              {activeSubscriptionsCount > 0 && (
                <span className="side-badge">{activeSubscriptionsCount}</span>
              )}
            </SideNavLink>

            <SideNavLink view="transactions" title="Transactions">
              <TransactionsNavIcon size={18} />
              <span className="sidebar-label">Transactions</span>
              <span className="side-badge">{entriesCount}</span>
            </SideNavLink>

            <SideNavLink view="documents" title="Documents">
              <DocumentsNavIcon size={18} />
              <span className="sidebar-label">Documents</span>
              {pendingDocsCount > 0 ? (
                <span className="side-badge is-pending">{pendingDocsCount}</span>
              ) : (
                <span className="side-badge">{totalDocsCount}</span>
              )}
            </SideNavLink>

            <SideNavLink view="copilot" title="AI Copilot">
              <CopilotAvatarIcon size={20} />
              <span className="sidebar-label">AI Copilot</span>
              <span className="side-badge is-mint">RAG</span>
            </SideNavLink>

            <SideNavLink view="settings" title="Settings">
              <SettingsNavIcon size={18} />
              <span className="sidebar-label">Settings</span>
              {taxonomyIsCustom && <span className="side-badge is-mint">Custom</span>}
            </SideNavLink>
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

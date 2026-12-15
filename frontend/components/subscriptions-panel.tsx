"use client";

import { useId, useMemo, useRef, useState } from "react";

import { getCategoryMeta, type CategoryMainItem } from "@/lib/categories";
import { GlassSelect, type GlassSelectOption } from "./glass-select";
import {
  apiDelete,
  apiPatch,
  errorMessage,
  formatLongIsoDate,
  money,
  toCents,
  type Subscription,
  type SubscriptionListResponse,
  type SubscriptionStatus,
} from "@/lib/ledger";
import { CheckCircleIcon, SubscriptionNavIcon } from "./nav-icons";
import { SubscriptionPlanRow } from "./subscriptions/plan-row";
import { SubscriptionDrawer } from "./subscriptions/subscription-drawer";
import { useToast } from "./toast";

type StatusFilter = "all" | SubscriptionStatus;
type SubSort = "renewal" | "highest" | "counterparty";

const SORT_OPTIONS: GlassSelectOption[] = [
  { value: "renewal", label: "Next renewal", hint: "Soonest charge first" },
  { value: "highest", label: "Highest monthly", hint: "Largest monthly impact" },
  { value: "counterparty", label: "Counterparty (A to Z)", hint: "Alphabetical order" },
];

function splitCurrencyOptical(formatted: string): { main: string; cents: string | null } {
  const match = formatted.match(/^(.*?)(\.\d{2})(\s*[A-Z]{3})?$/);
  if (!match) return { main: formatted, cents: null };
  return {
    main: match[1],
    cents: match[2] + (match[3] ?? ""),
  };
}

function SkeletonSubscriptions() {
  return (
    <div className="sub-skeleton-wrap" role="status" aria-label="Loading subscriptions">
      <span className="sr-only">Loading recurring subscriptions…</span>
      <section className="kpi-deck sub-bento-deck" aria-hidden="true">
        <div className="kpi-card is-hero is-sub-hero skeleton-card">
          <div className="kpi-card-top">
            <span className="skeleton is-hero-tone skel-kpi-label" />
            <span className="skeleton is-hero-tone skel-kpi-pill" />
          </div>
          <span className="skeleton is-hero-tone skel-kpi-hero-val" />
          <span className="skeleton is-hero-tone skel-kpi-track" />
          <span className="skeleton is-hero-tone skel-kpi-caption" />
        </div>
        {[0, 1, 2].map((idx) => (
          <div key={idx} className="kpi-card skeleton-card">
            <div className="kpi-card-top">
              <span className="skeleton skel-kpi-label" />
              <span className="skeleton skel-kpi-icon" />
            </div>
            <span className="skeleton skel-kpi-val" />
            <span className="skeleton skel-kpi-caption" />
          </div>
        ))}
      </section>
      <section className="card sub-list-card skeleton-card" aria-hidden="true">
        <div className="skel-table">
          {[0, 1, 2, 3].map((idx) => (
            <div key={idx} className="skel-table-row">
              <div className="skel-table-main">
                <span className="skeleton skel-avatar" />
                <div className="skel-table-copy">
                  <span className="skeleton skel-line-lg" />
                  <span className="skeleton skel-line-sm" />
                </div>
              </div>
              <span className="skeleton skel-chip skel-hide-sm" />
              <span className="skeleton skel-date skel-hide-sm" />
              <span className="skeleton skel-amount" />
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

export type SubscriptionsPanelProps = {
  data: SubscriptionListResponse | null;
  loading: boolean;
  error: string;
  currency: string;
  fxRates?: Record<string, number>;
  taxonomy?: readonly CategoryMainItem[];
  onRefresh: () => void;
  onOpenSettings?: () => void;
};

export function SubscriptionsPanel({
  data,
  loading,
  error,
  currency,
  fxRates,
  taxonomy,
  onRefresh,
  onOpenSettings,
}: SubscriptionsPanelProps) {
  const rawHatchId = useId();
  const hatchId = "sub-hero-hatch-" + rawHatchId.replace(/[^a-zA-Z0-9_-]/g, "");
  const { toast } = useToast();

  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [sortBy, setSortBy] = useState<SubSort>("renewal");
  const [search, setSearch] = useState("");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editingSub, setEditingSub] = useState<Subscription | null>(null);
  const [busySubId, setBusySubId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [actionError, setActionError] = useState("");

  const displayCurrency = data?.summary.currency || currency || "USD";
  const allSubs = data?.subscriptions ?? [];
  const summary = data?.summary ?? null;

  const filteredSubs = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = allSubs.filter((sub) => {
      if (statusFilter !== "all" && sub.status !== statusFilter) return false;
      if (q) {
        const catMeta = getCategoryMeta(sub.category, sub.direction, taxonomy);
        const hay = [
          sub.counterparty,
          sub.description,
          sub.category,
          catMeta.label,
          sub.cadence_label,
          sub.schedule_summary,
          sub.notes,
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const sorted = [...list];
    if (sortBy === "highest") {
      sorted.sort((a, b) => toCents(b.monthly_equivalent) - toCents(a.monthly_equivalent));
    } else if (sortBy === "counterparty") {
      sorted.sort((a, b) =>
        a.counterparty.localeCompare(b.counterparty, undefined, { sensitivity: "base" }),
      );
    } else {
      const rank: Record<SubscriptionStatus, number> = { active: 0, paused: 1, cancelled: 2 };
      sorted.sort((a, b) => {
        if (rank[a.status] !== rank[b.status]) return rank[a.status] - rank[b.status];
        return a.next_charge_on.localeCompare(b.next_charge_on);
      });
    }
    return sorted;
  }, [allSubs, statusFilter, search, sortBy, taxonomy]);

  const nextUpcomingSub = useMemo(() => {
    const actives = allSubs
      .filter((s) => s.status === "active")
      .sort((a, b) => a.next_charge_on.localeCompare(b.next_charge_on));
    return actives[0] ?? null;
  }, [allSubs]);

  const rowBusyRef = useRef(false);

  async function handleStatusTransition(sub: Subscription, nextStatus: SubscriptionStatus) {
    if (busySubId || rowBusyRef.current) return;
    rowBusyRef.current = true;
    setActionError("");
    setBusySubId(sub.id);
    try {
      const updated = await apiPatch<Subscription>(
        "/subscriptions/" + encodeURIComponent(sub.id),
        { status: nextStatus },
      );
      toast({
        tone: nextStatus === "cancelled" ? "info" : "success",
        title:
          nextStatus === "paused"
            ? "Subscription paused"
            : nextStatus === "cancelled"
              ? "Subscription cancelled"
              : "Subscription resumed",
        description:
          nextStatus === "active"
            ? `${updated.counterparty} resumes · next charge ${formatLongIsoDate(updated.next_charge_on)}`
            : `${updated.counterparty} will not auto-bill while ${nextStatus}.`,
      });
      onRefresh();
    } catch (err) {
      const msg = errorMessage(err);
      setActionError(msg);
      toast({ tone: "warning", title: "Could not update subscription", description: msg });
    } finally {
      rowBusyRef.current = false;
      setBusySubId(null);
    }
  }

  async function handleInlineDelete(sub: Subscription) {
    if (busySubId || rowBusyRef.current) return;
    rowBusyRef.current = true;
    setActionError("");
    setBusySubId(sub.id);
    try {
      await apiDelete<{ deleted: boolean; subscription_id: string; deleted_entries: number }>(
        "/subscriptions/" + encodeURIComponent(sub.id),
      );
      setConfirmDeleteId(null);
      toast({
        tone: "danger",
        title: "Subscription deleted",
        description: `Removed ${sub.counterparty}. Past ledger entries were kept.`,
      });
      onRefresh();
    } catch (err) {
      const msg = errorMessage(err);
      setActionError(msg);
      toast({ tone: "warning", title: "Could not delete subscription", description: msg });
    } finally {
      rowBusyRef.current = false;
      setBusySubId(null);
    }
  }

  if (loading && !data) {
    return <SkeletonSubscriptions />;
  }

  const monthlyExpFormatted = money(
    summary?.monthly_recurring_expenses ?? "0.00",
    displayCurrency,
  );
  const heroMoneyParts = splitCurrencyOptical(monthlyExpFormatted);
  const annualExpFormatted = money(
    summary?.annual_recurring_expenses ?? "0.00",
    displayCurrency,
  );
  const upcomingFormatted = money(summary?.upcoming_30d_total ?? "0.00", displayCurrency);
  const upcomingParts = splitCurrencyOptical(upcomingFormatted);
  const monthlyIncomeCents = toCents(summary?.monthly_recurring_income ?? "0.00");

  const totalPlanCount =
    (summary?.active_count ?? 0) + (summary?.paused_count ?? 0) + (summary?.cancelled_count ?? 0);
  const activeSharePct =
    totalPlanCount > 0 ? Math.round(((summary?.active_count ?? 0) / totalPlanCount) * 100) : 0;

  return (
    <div className="subscriptions-view-stage" id="subscriptions">
      {error && (
        <div className="msg-error" role="alert">
          <span>{error} </span>
          <button type="button" className="text-link-btn" onClick={onRefresh}>
            Retry
          </button>
        </div>
      )}

      {/* 4-Tile Asymmetric Apple-Wallet KPI Bento */}
      <section className="kpi-deck sub-bento-deck" aria-label="Recurring subscriptions summary">
        <div className="kpi-card is-hero is-sub-hero">
          <div className="kpi-card-top">
            <span className="kpi-label">Monthly run rate</span>
            <span className="hero-status-pill is-pos">
              {annualExpFormatted}/yr
            </span>
          </div>
          <div className="kpi-hero-figure">
            {heroMoneyParts.main}
            {heroMoneyParts.cents && (
              <span className="kpi-figure-cents">{heroMoneyParts.cents}</span>
            )}
          </div>
          <div className="hero-flow-track" aria-hidden="true">
            <svg
              className="hero-flow-stripes"
              width="100%"
              height="100%"
              preserveAspectRatio="none"
            >
              <defs>
                <pattern
                  id={hatchId}
                  width="6"
                  height="6"
                  patternTransform="rotate(45 0 0)"
                  patternUnits="userSpaceOnUse"
                >
                  <line
                    x1="0"
                    y1="0"
                    x2="0"
                    y2="6"
                    stroke="rgba(244, 245, 240, 0.24)"
                    strokeWidth="1.8"
                  />
                </pattern>
              </defs>
              <rect width="100%" height="100%" fill={`url(#${hatchId})`} />
            </svg>
            {totalPlanCount > 0 && activeSharePct > 0 ? (
              <div className="hero-flow-bars">
                <span
                  className="hero-flow-in"
                  style={{ width: `${Math.max(10, Math.min(100, activeSharePct))}%` }}
                />
              </div>
            ) : (
              <span className="hero-flow-empty" />
            )}
          </div>
          <p className="hero-foot-meta">
            {summary?.active_count ?? 0} active {(summary?.active_count ?? 0) === 1 ? "plan" : "plans"} ·{" "}
            {monthlyIncomeCents > 0
              ? `${money(summary?.monthly_recurring_income ?? "0.00", displayCurrency)}/mo recurring income`
              : "Auto-posted to ledger on cycle date"}
          </p>
        </div>

        <div className="kpi-card is-outflow is-sub-upcoming">
          <div className="kpi-card-top">
            <span className="kpi-label">Next 30 days</span>
            <span className="kpi-icon-badge is-out" aria-hidden="true">
              <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
                <rect x="2.5" y="3.5" width="11" height="10" rx="2" stroke="currentColor" strokeWidth="1.6" />
                <path d="M2.5 6.8h11M5.5 2.2v2.4M10.5 2.2v2.4" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
              </svg>
            </span>
          </div>
          <div className="kpi-figure is-out">
            {upcomingParts.main}
            {upcomingParts.cents && <span className="kpi-figure-cents">{upcomingParts.cents}</span>}
          </div>
          <p className="kpi-caption">
            {(summary?.upcoming_count ?? 0) > 0
              ? `${summary?.upcoming_count} upcoming ${summary?.upcoming_count === 1 ? "renewal" : "renewals"}`
              : "No charges due in 30 days"}
          </p>
        </div>

        <div
          className={
            "kpi-card is-inflow is-sub-active is-interactive" +
            (statusFilter === "active" ? " is-active-filter" : "")
          }
          role="button"
          tabIndex={0}
          aria-pressed={statusFilter === "active"}
          onClick={() => setStatusFilter((prev) => (prev === "active" ? "all" : "active"))}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              setStatusFilter((prev) => (prev === "active" ? "all" : "active"));
            }
          }}
        >
          <div className="kpi-card-top">
            <span className="kpi-label">Active plans</span>
            <span className="kpi-icon-badge is-in" aria-hidden="true">
              <SubscriptionNavIcon size={15} />
            </span>
          </div>
          <div className="kpi-figure is-in">{summary?.active_count ?? 0}</div>
          <p className="kpi-caption">
            {nextUpcomingSub
              ? `Next: ${nextUpcomingSub.counterparty} · ${formatLongIsoDate(nextUpcomingSub.next_charge_on)}`
              : "No active plans yet"}
          </p>
        </div>

        <div
          className={
            "kpi-card is-unpaid is-sub-paused is-interactive" +
            (statusFilter === "paused" || statusFilter === "cancelled" ? " is-active-filter" : "")
          }
          role="button"
          tabIndex={0}
          aria-pressed={statusFilter === "paused"}
          onClick={() => setStatusFilter((prev) => (prev === "paused" ? "all" : "paused"))}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              setStatusFilter((prev) => (prev === "paused" ? "all" : "paused"));
            }
          }}
        >
          <div className="kpi-card-top">
            <span className="kpi-label">Paused &amp; cancelled</span>
            <span className="kpi-icon-badge is-open" aria-hidden="true">
              <CheckCircleIcon size={15} />
            </span>
          </div>
          <div className="kpi-figure is-open">
            {(summary?.paused_count ?? 0) + (summary?.cancelled_count ?? 0)}
          </div>
          <p className="kpi-caption">
            {summary && (summary.paused_count > 0 || summary.cancelled_count > 0)
              ? `${summary.paused_count} paused · ${summary.cancelled_count} cancelled`
              : "All plans actively billing"}
          </p>
        </div>
      </section>

      {/* Main Subscriptions Directory Card */}
      <section className="card sub-list-card" aria-labelledby="subscriptions-list-heading">
        <div className="card-head sub-card-head">
          <div className="card-title-group">
            <h2 id="subscriptions-list-heading">Recurring plans</h2>
            <span className="count-pill">{filteredSubs.length}</span>
          </div>

          <button
            type="button"
            className="btn-compact btn-compact-brand sub-add-cta"
            onClick={() => {
              setEditingSub(null);
              setDrawerOpen(true);
            }}
          >
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path
                d="M8 3.25v9.5M3.25 8h9.5"
                stroke="currentColor"
                strokeWidth="1.9"
                strokeLinecap="round"
              />
            </svg>
            <span>Add subscription</span>
          </button>
        </div>

        {actionError && (
          <p className="msg-error" role="alert" style={{ marginBottom: "0.75rem" }}>
            {actionError}
          </p>
        )}

        <div className="toolbar sub-toolbar">
          <div className="filter-pills" role="group" aria-label="Filter subscriptions by status">
            {(
              [
                { id: "all", label: "All", count: allSubs.length },
                { id: "active", label: "Active", count: summary?.active_count ?? 0 },
                { id: "paused", label: "Paused", count: summary?.paused_count ?? 0 },
                { id: "cancelled", label: "Cancelled", count: summary?.cancelled_count ?? 0 },
              ] as const
            ).map((tab) => (
              <button
                key={tab.id}
                type="button"
                className={"filter-pill" + (statusFilter === tab.id ? " is-active" : "")}
                aria-pressed={statusFilter === tab.id}
                onClick={() => setStatusFilter(tab.id)}
              >
                <span>{tab.label}</span>
                {tab.count > 0 && <span className="sub-filter-count">{tab.count}</span>}
              </button>
            ))}
          </div>

          <div className="toolbar-right">
            <GlassSelect
              compact
              className="toolbar-glass-select sort-glass-select"
              ariaLabel="Sort subscriptions"
              value={sortBy}
              options={SORT_OPTIONS}
              onChange={(next) => setSortBy(next as SubSort)}
            />

            <div className="search-box">
              <svg
                className="search-icon"
                width="15"
                height="15"
                viewBox="0 0 16 16"
                fill="none"
                aria-hidden="true"
              >
                <circle cx="7.25" cy="7.25" r="4.75" stroke="currentColor" strokeWidth="1.5" />
                <path
                  d="m11 11 3 3"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                />
              </svg>
              <input
                id="subscriptions-search"
                name="subscriptions-search"
                className="search-input"
                type="search"
                aria-label="Search subscriptions"
                placeholder="Search subscriptions"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </div>
          </div>
        </div>

        {filteredSubs.length === 0 ? (
          <div className="empty-box sub-empty-box">
            {allSubs.length > 0 ? (
              <>
                <p>No subscriptions match your active filter.</p>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => {
                    setStatusFilter("all");
                    setSearch("");
                  }}
                >
                  Reset filters
                </button>
              </>
            ) : (
              <>
                <p>
                  No recurring subscriptions tracked yet. Add a subscription here or ask AI Copilot
                  to schedule one (for example, &ldquo;Add Netflix $17.99 monthly&rdquo;).
                </p>
                <button
                  type="button"
                  className="btn btn-brand"
                  onClick={() => {
                    setEditingSub(null);
                    setDrawerOpen(true);
                  }}
                >
                  + Add first subscription
                </button>
              </>
            )}
          </div>
        ) : (
          <ul className="sub-list" aria-label="Recurring subscriptions list">
            {filteredSubs.map((sub) => (
              <SubscriptionPlanRow
                key={sub.id}
                sub={sub}
                displayCurrency={displayCurrency}
                taxonomy={taxonomy}
                isRowBusy={busySubId === sub.id}
                anyRowBusy={Boolean(busySubId)}
                isDeletingThis={confirmDeleteId === sub.id}
                onEdit={(target) => {
                  setEditingSub(target);
                  setDrawerOpen(true);
                }}
                onStatusTransition={(target, nextStatus) => {
                  void handleStatusTransition(target, nextStatus);
                }}
                onRequestDelete={setConfirmDeleteId}
                onCancelDelete={() => setConfirmDeleteId(null)}
                onConfirmDelete={(target) => {
                  void handleInlineDelete(target);
                }}
              />
            ))}
          </ul>
        )}
      </section>

      <SubscriptionDrawer
        open={drawerOpen}
        subscription={editingSub}
        currency={displayCurrency}
        fxRates={fxRates}
        taxonomy={taxonomy}
        onOpenSettings={onOpenSettings}
        onClose={() => {
          setDrawerOpen(false);
          setEditingSub(null);
        }}
        onSaved={() => {
          setDrawerOpen(false);
          setEditingSub(null);
          onRefresh();
        }}
        onDeleted={() => {
          setDrawerOpen(false);
          setEditingSub(null);
          onRefresh();
        }}
      />
    </div>
  );
}

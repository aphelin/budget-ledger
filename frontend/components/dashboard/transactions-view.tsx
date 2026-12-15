"use client";

import { useMemo } from "react";

import { CategoryIcon, getCategoryMeta, type CategoryMainItem } from "@/lib/categories";
import { GlassSelect, type GlassSelectOption } from "../glass-select";
import {
  formatCents,
  money,
  originalUrl,
  shortDate,
  type LedgerEntry,
  type Overview,
} from "@/lib/ledger";
import { SubscriptionNavIcon } from "../nav-icons";
import { PAGE_SIZE, SORT_OPTIONS, convertedBaseHint, isPaidInPeriod } from "./helpers";
import { OpticalMoney, SkeletonEntriesTable, SkeletonKpiDeck } from "./primitives";
import type {
  EntryFilter,
  EntrySort,
  FilteredTxStats,
  InspectorOpenOptions,
  WorkspaceView,
} from "./types";

const ENTRY_FILTER_TABS = [
  { id: "all", label: "All" },
  { id: "expense", label: "Expenses" },
  { id: "income", label: "Income" },
  { id: "pending", label: "Pending" },
  { id: "recurring", label: "Recurring" },
] as const;

export type TransactionsViewProps = {
  currentOverview: Overview | null;
  overviewError: string;
  filteredEntries: LedgerEntry[];
  visibleEntries: LedgerEntry[];
  filteredTxStats: FilteredTxStats;
  activeCurrency: string;
  fxRates?: Record<string, number>;
  activePeriodLabel: string;
  activeEndDate: string;
  month: string;
  taxonomy: readonly CategoryMainItem[];
  entryFilter: EntryFilter;
  onSetEntryFilter: (next: EntryFilter) => void;
  onToggleEntryFilter: (target: EntryFilter) => void;
  entrySort: EntrySort;
  onSetEntrySort: (next: EntrySort) => void;
  categoryFilter: string | null;
  onSetCategoryFilter: (next: string | null) => void;
  availableCategories: string[];
  searchQuery: string;
  onSetSearchQuery: (next: string) => void;
  activeSubscriptionsCount: number;
  entryActionError: string;
  markingPaidId: string | null;
  onQuickMarkPaid: (entry: LedgerEntry) => void;
  onOpenInspector: (documentId: string, opts?: InspectorOpenOptions) => void;
  onNavigate: (view: WorkspaceView) => void;
  onOpenManualDrawer: () => void;
  onExportCsv: () => void;
  onResetFilters: () => void;
  onLoadMoreEntries: () => void;
  onShowAllEntries: () => void;
  onShowLessEntries: () => void;
};

export function TransactionsView({
  currentOverview,
  overviewError,
  filteredEntries,
  visibleEntries,
  filteredTxStats,
  activeCurrency,
  fxRates,
  activePeriodLabel,
  activeEndDate,
  month,
  taxonomy,
  entryFilter,
  onSetEntryFilter,
  onToggleEntryFilter,
  entrySort,
  onSetEntrySort,
  categoryFilter,
  onSetCategoryFilter,
  availableCategories,
  searchQuery,
  onSetSearchQuery,
  activeSubscriptionsCount,
  entryActionError,
  markingPaidId,
  onQuickMarkPaid,
  onOpenInspector,
  onNavigate,
  onOpenManualDrawer,
  onExportCsv,
  onResetFilters,
  onLoadMoreEntries,
  onShowAllEntries,
  onShowLessEntries,
}: TransactionsViewProps) {
  const categorySelectOptions = useMemo<GlassSelectOption[]>(() => {
    const base: GlassSelectOption[] = [{ value: "", label: "All categories" }];
    const seen = new Set<string>();
    for (const cat of availableCategories) {
      if (seen.has(cat)) continue;
      seen.add(cat);
      const catMeta = getCategoryMeta(cat, null, taxonomy);
      base.push({
        value: cat,
        label: catMeta.label,
        hint: catMeta.isSubcategory ? catMeta.mainLabel : undefined,
        dotColor: catMeta.dotColor,
        icon: <CategoryIcon icon={catMeta.icon} size={15} />,
      });
    }
    if (categoryFilter && !seen.has(categoryFilter.toLowerCase())) {
      const filterMeta = getCategoryMeta(categoryFilter, null, taxonomy);
      base.push({
        value: categoryFilter,
        label: filterMeta.label,
        hint: filterMeta.isSubcategory ? filterMeta.mainLabel : "Main category group",
        dotColor: filterMeta.dotColor,
        icon: <CategoryIcon icon={filterMeta.icon} size={15} />,
      });
    }
    return base;
  }, [availableCategories, categoryFilter, taxonomy]);

  return (
    <div className="transactions-view-stage">
      <section className="kpi-deck view-bento-strip" aria-label="Filtered transaction summary">
        {!currentOverview ? (
          !overviewError && <SkeletonKpiDeck />
        ) : (
          <>
            <div className="kpi-card is-hero is-compact-tile">
              <div className="kpi-card-top">
                <span className="kpi-label">Filtered net</span>
                <span
                  className={
                    "hero-status-pill " +
                    (filteredTxStats.netSign === "positive"
                      ? "is-pos"
                      : filteredTxStats.netSign === "negative"
                        ? "is-neg"
                        : "is-flat")
                  }
                >
                  {filteredEntries.length} {filteredEntries.length === 1 ? "entry" : "entries"}
                </span>
              </div>
              <div className="kpi-hero-figure is-compact-val">
                {filteredTxStats.netSign === "negative" && <span aria-hidden="true">−</span>}
                {filteredTxStats.netSign === "positive" && <span aria-hidden="true">+</span>}
                <span>
                  <OpticalMoney
                    value={formatCents(Math.abs(filteredTxStats.netCents), activeCurrency)}
                  />
                </span>
              </div>
              <p className="hero-foot-meta">
                {activePeriodLabel || "Active period"} ·{" "}
                {formatCents(filteredTxStats.volumeCents, activeCurrency)} volume
              </p>
            </div>

            <div
              className={
                "kpi-card is-inflow is-compact-tile is-interactive" +
                (entryFilter === "income" ? " is-active-filter" : "")
              }
              role="button"
              tabIndex={0}
              aria-pressed={entryFilter === "income"}
              onClick={() => onToggleEntryFilter("income")}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onToggleEntryFilter("income");
                }
              }}
            >
              <div className="kpi-card-top">
                <span className="kpi-label">Filtered cash in</span>
                <span className="kpi-icon-badge is-in" aria-hidden="true">
                  <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
                    <path
                      d="M4.5 11.5 11.5 4.5M11.5 4.5H6.25M11.5 4.5v5.25"
                      stroke="currentColor"
                      strokeWidth="1.8"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </span>
              </div>
              <div className="kpi-figure is-in">
                <OpticalMoney value={formatCents(filteredTxStats.inflowCents, activeCurrency)} />
              </div>
              <p className="kpi-caption">
                {filteredTxStats.inflowCount > 0
                  ? `${filteredTxStats.inflowCount} settled ${filteredTxStats.inflowCount === 1 ? "inflow" : "inflows"}`
                  : "No paid inflows"}
              </p>
            </div>

            <div
              className={
                "kpi-card is-outflow is-compact-tile is-interactive" +
                (entryFilter === "expense" ? " is-active-filter" : "")
              }
              role="button"
              tabIndex={0}
              aria-pressed={entryFilter === "expense"}
              onClick={() => onToggleEntryFilter("expense")}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onToggleEntryFilter("expense");
                }
              }}
            >
              <div className="kpi-card-top">
                <span className="kpi-label">Filtered cash out</span>
                <span className="kpi-icon-badge is-out" aria-hidden="true">
                  <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
                    <path
                      d="M4.5 4.5 11.5 11.5M11.5 11.5H6.25M11.5 11.5V6.25"
                      stroke="currentColor"
                      strokeWidth="1.8"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </span>
              </div>
              <div className="kpi-figure is-out">
                <OpticalMoney value={formatCents(filteredTxStats.outflowCents, activeCurrency)} />
              </div>
              <p className="kpi-caption">
                {filteredTxStats.outflowCount > 0
                  ? `${filteredTxStats.outflowCount} settled ${filteredTxStats.outflowCount === 1 ? "expense" : "expenses"}`
                  : "No paid expenses"}
              </p>
            </div>

            <div
              className={
                "kpi-card is-unpaid is-compact-tile is-interactive" +
                (entryFilter === "pending" ? " is-active-filter" : "")
              }
              role="button"
              tabIndex={0}
              aria-pressed={entryFilter === "pending"}
              onClick={() => onToggleEntryFilter("pending")}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onToggleEntryFilter("pending");
                }
              }}
            >
              <div className="kpi-card-top">
                <span className="kpi-label">Open &amp; pending</span>
                <span className="kpi-icon-badge is-open" aria-hidden="true">
                  <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
                    <circle cx="8" cy="8" r="5.5" stroke="currentColor" strokeWidth="1.7" />
                    <path
                      d="M8 5.1v3.1l2.15 1.25"
                      stroke="currentColor"
                      strokeWidth="1.7"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </span>
              </div>
              <div className="kpi-figure is-open">
                <OpticalMoney value={formatCents(filteredTxStats.openCents, activeCurrency)} />
              </div>
              <p className="kpi-caption">
                {filteredTxStats.openCount > 0
                  ? `${filteredTxStats.openCount} pending ${filteredTxStats.openCount === 1 ? "item" : "items"}`
                  : "All items settled"}
              </p>
            </div>
          </>
        )}
      </section>

      <section className="card entries-card" id="entries" aria-labelledby="entries-heading">
        <div className="card-head entries-card-head">
          <div className="card-title-group">
            <h2 id="entries-heading">Approved entries</h2>
            <span className="count-pill">{filteredEntries.length}</span>
          </div>

          <div className="entries-head-actions">
            <button
              type="button"
              className="btn-compact btn-compact-secondary sub-ledger-jump-btn"
              onClick={() => onNavigate("subscriptions")}
            >
              <SubscriptionNavIcon size={14} />
              <span>
                Subscriptions
                {activeSubscriptionsCount > 0 ? ` (${activeSubscriptionsCount})` : ""}
              </span>
            </button>

            <button
              type="button"
              className="btn-compact btn-compact-brand"
              onClick={onOpenManualDrawer}
            >
              <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                <path
                  d="M8 3.25v9.5M3.25 8h9.5"
                  stroke="currentColor"
                  strokeWidth="1.9"
                  strokeLinecap="round"
                />
              </svg>
              <span>Add entry</span>
            </button>

            {filteredEntries.length > 0 && (
              <button
                type="button"
                className="btn-compact btn-compact-secondary"
                onClick={onExportCsv}
              >
                Export CSV
              </button>
            )}
          </div>
        </div>

        {entryActionError && (
          <p className="msg-error" role="alert" style={{ marginBottom: "0.75rem" }}>
            {entryActionError}
          </p>
        )}

        <div className="toolbar">
          <div className="filter-pills" role="group" aria-label="Filter entries">
            {ENTRY_FILTER_TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                className={"filter-pill" + (entryFilter === tab.id ? " is-active" : "")}
                aria-pressed={entryFilter === tab.id}
                onClick={() => onSetEntryFilter(tab.id)}
              >
                {tab.label}
              </button>
            ))}
            {categoryFilter && (
              <button
                type="button"
                className="filter-pill filter-pill-category"
                onClick={() => onSetCategoryFilter(null)}
              >
                {getCategoryMeta(categoryFilter, null, taxonomy).label} ×
              </button>
            )}
          </div>

          <div className="toolbar-right">
            {availableCategories.length > 0 && (
              <GlassSelect
                compact
                className="toolbar-glass-select category-filter-select"
                ariaLabel="Filter by category"
                value={categoryFilter ?? ""}
                options={categorySelectOptions}
                placeholder="All categories"
                onChange={(next) => onSetCategoryFilter(next || null)}
              />
            )}

            <GlassSelect
              compact
              className="toolbar-glass-select sort-glass-select"
              ariaLabel="Sort entries"
              value={entrySort}
              options={SORT_OPTIONS}
              onChange={(next) => onSetEntrySort(next as EntrySort)}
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
                id="transactions-search"
                name="transactions-search"
                className="search-input"
                type="search"
                aria-label="Search entries"
                placeholder="Search entries"
                value={searchQuery}
                onChange={(event) => onSetSearchQuery(event.target.value)}
              />
            </div>
          </div>
        </div>

        <div className="entries-region" tabIndex={0} role="region" aria-label="Approved entries">
          {!currentOverview ? (
            !overviewError && <SkeletonEntriesTable />
          ) : filteredEntries.length > 0 ? (
            <table className="entries-table">
              <thead>
                <tr>
                  <th scope="col">Entry</th>
                  <th scope="col" className="col-cat">
                    Category
                  </th>
                  <th scope="col" className="col-date">
                    Date
                  </th>
                  <th scope="col" className="col-status">
                    Status
                  </th>
                  <th scope="col" className="col-action">
                    Actions
                  </th>
                  <th scope="col" className="col-amount">
                    Amount
                  </th>
                </tr>
              </thead>
              <tbody>
                {visibleEntries.map((entry) => {
                  const paid = isPaidInPeriod(entry, activeEndDate, month);
                  const dateIso = paid ? entry.paid_on : entry.issued_on;
                  const catMeta = getCategoryMeta(entry.category, entry.direction, taxonomy);
                  const label = entry.counterparty ?? entry.description ?? "View original";
                  const isMarking = markingPaidId === entry.id;
                  const baseHint = convertedBaseHint(entry, activeCurrency, fxRates);

                  return (
                    <tr key={entry.id}>
                      <th scope="row">
                        <div className="entry-main">
                          <span className={"cat-avatar " + catMeta.tone} aria-hidden="true">
                            <CategoryIcon icon={catMeta.icon} size={18} />
                          </span>
                          <div className="entry-text">
                            <div className="entry-head-line">
                              <a
                                className="entry-link"
                                href={originalUrl(entry.document_id)}
                                target="_blank"
                                rel="noreferrer"
                              >
                                {label}
                              </a>
                              {entry.reference && (
                                <span className="entry-ref">{entry.reference}</span>
                              )}
                            </div>
                            {entry.description && entry.counterparty && (
                              <span className="entry-sub">{entry.description}</span>
                            )}
                            {(entry.subscription_id || entry.is_recurring) && (
                              <div className="entry-desktop-recurring-row">
                                <button
                                  type="button"
                                  className="recurring-badge entry-desktop-recurring"
                                  title="Open recurring subscriptions"
                                  onClick={() => onNavigate("subscriptions")}
                                >
                                  <SubscriptionNavIcon size={12} />
                                  <span>{entry.cadence_label || "Recurring"}</span>
                                </button>
                              </div>
                            )}
                            <div className="compact-row-meta">
                              <span className={"category-chip " + catMeta.tone}>
                                {catMeta.label}
                              </span>
                              {(entry.subscription_id || entry.is_recurring) && (
                                <button
                                  type="button"
                                  className="recurring-badge"
                                  title="Open recurring subscriptions"
                                  onClick={() => onNavigate("subscriptions")}
                                >
                                  <SubscriptionNavIcon size={12} />
                                  <span>{entry.cadence_label || "Recurring"}</span>
                                </button>
                              )}
                              <span>{shortDate(dateIso)}</span>
                              <span className={"status-pill " + (paid ? "is-paid" : "is-open")}>
                                {paid ? "Paid" : "Pending"}
                              </span>
                              {!paid && (
                                <button
                                  type="button"
                                  className="mark-paid-pill"
                                  disabled={isMarking}
                                  onClick={() => onQuickMarkPaid(entry)}
                                >
                                  {isMarking ? "Saving…" : "Mark paid"}
                                </button>
                              )}
                              <button
                                type="button"
                                className="view-file-btn"
                                onClick={() =>
                                  onOpenInspector(entry.document_id, {
                                    fallbackName: label,
                                    entry,
                                    tab: "document",
                                  })
                                }
                              >
                                View file
                              </button>
                              <button
                                type="button"
                                className="row-edit-btn"
                                onClick={() =>
                                  onOpenInspector(entry.document_id, {
                                    fallbackName: label,
                                    entry,
                                    tab: "edit",
                                  })
                                }
                              >
                                Edit
                              </button>
                            </div>
                          </div>
                        </div>
                      </th>
                      <td className="col-cat">
                        <button
                          type="button"
                          className={"category-chip is-clickable " + catMeta.tone}
                          onClick={() =>
                            onSetCategoryFilter(categoryFilter === catMeta.id ? null : catMeta.id)
                          }
                        >
                          {catMeta.label}
                        </button>
                      </td>
                      <td className="col-date entry-date" title={dateIso ?? undefined}>
                        {shortDate(dateIso)}
                      </td>
                      <td className="col-status">
                        <span className={"status-pill " + (paid ? "is-paid" : "is-open")}>
                          {paid ? "Paid" : "Pending"}
                        </span>
                      </td>
                      <td className="col-action">
                        <div className="row-actions">
                          {!paid && (
                            <button
                              type="button"
                              className="mark-paid-pill"
                              disabled={isMarking}
                              onClick={() => onQuickMarkPaid(entry)}
                            >
                              {isMarking ? "Saving…" : "Mark paid"}
                            </button>
                          )}
                          <button
                            type="button"
                            className="view-file-btn"
                            onClick={() =>
                              onOpenInspector(entry.document_id, {
                                fallbackName: label,
                                entry,
                                tab: "document",
                              })
                            }
                          >
                            View file
                          </button>
                          <button
                            type="button"
                            className="row-edit-btn"
                            onClick={() =>
                              onOpenInspector(entry.document_id, {
                                fallbackName: label,
                                entry,
                                tab: "edit",
                              })
                            }
                          >
                            Edit
                          </button>
                        </div>
                      </td>
                      <td
                        className={
                          "entry-amount" + (entry.direction === "income" ? " is-income" : "")
                        }
                      >
                        {baseHint ? (
                          <div className="amount-stack is-table">
                            <span>{money(entry.amount, entry.currency)}</span>
                            <span className="fx-base-pill">{baseHint}</span>
                          </div>
                        ) : (
                          <span>{money(entry.amount, entry.currency)}</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          ) : (
            <div className="empty-box">
              {currentOverview && currentOverview.entries.length > 0 ? (
                <>
                  <p>No entries match your active filters.</p>
                  <button type="button" className="btn btn-secondary" onClick={onResetFilters}>
                    Reset filters
                  </button>
                </>
              ) : (
                <p>No approved entries for {activePeriodLabel || "this period"}.</p>
              )}
            </div>
          )}
        </div>

        {filteredEntries.length > PAGE_SIZE && (
          <div className="list-pagination-bar" role="navigation" aria-label="Entries pagination">
            <span className="pagination-summary">
              Showing {visibleEntries.length} of {filteredEntries.length} entries
            </span>
            <div className="pagination-actions">
              {visibleEntries.length < filteredEntries.length ? (
                <>
                  <button
                    type="button"
                    className="btn-compact btn-compact-secondary"
                    onClick={onLoadMoreEntries}
                  >
                    Load more (+{Math.min(PAGE_SIZE, filteredEntries.length - visibleEntries.length)}
                    )
                  </button>
                  <button
                    type="button"
                    className="btn-compact btn-compact-ghost"
                    onClick={onShowAllEntries}
                  >
                    Show all
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  className="btn-compact btn-compact-ghost"
                  onClick={onShowLessEntries}
                >
                  Show less
                </button>
              )}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

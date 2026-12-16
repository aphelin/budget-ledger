"use client";

import { useId, useMemo, useState, type FormEvent } from "react";

import {
  CategoryIcon,
  EXPENSE_CATEGORIES,
  POPULAR_BUDGET_CATEGORIES,
  TONE_DOT_COLOR,
  getCategoryMeta,
  resolveTaxonomy,
  type CategoryMainItem,
} from "@/lib/categories";
import { GlassSelect, type GlassSelectOption } from "./glass-select";
import {
  entryBaseCents,
  errorMessage,
  formatCents,
  monthBounds,
  normalizeAmountInput,
  toCents,
  todayIso,
  type CategoryBudget,
  type Overview,
} from "@/lib/ledger";
import { currencyMinorUnits, quantizeDecimal } from "@/lib/money";
import { BudgetsNavIcon, CheckCircleIcon, SettingsNavIcon } from "./nav-icons";

export type BudgetPanelProps = {
  overview: Overview;
  /** null while the saved limits are loading or failed to load; editing stays locked until then. */
  budgets: CategoryBudget[] | null;
  selectedCategory: string | null;
  taxonomy?: readonly CategoryMainItem[];
  onSelectCategory: (cat: string | null) => void;
  onSaveBudgets: (budgets: CategoryBudget[]) => Promise<void>;
  onOpenSettings?: () => void;
};

type BudgetRowData = {
  category: string;
  spentCents: number;
  openCents: number;
  entryCount: number;
  limitCents: number | null;
  pct: number | null;
  sharePct: number;
  toneClass: "ok" | "warn" | "over" | "share";
};

type DraftBudgetRow = {
  category: string;
  monthly_limit: string;
};

function splitCurrencyOptical(formatted: string): { main: string; cents: string | null } {
  const match = formatted.match(/^(.*?)(\.\d{2})(\s*[A-Z]{3})?$/);
  if (!match) return { main: formatted, cents: null };
  return {
    main: match[1],
    cents: match[2] + (match[3] ?? ""),
  };
}

function computeBudgetMonthScale(startDate: string | null, endDate: string | null): number {
  if (!startDate || !endDate || endDate < startDate) return 1;
  const startMonth = startDate.slice(0, 7);
  const endMonth = endDate.slice(0, 7);
  const startBounds = monthBounds(startMonth);
  const endBounds = monthBounds(endMonth);

  if (startDate === startBounds.startDate && endDate === endBounds.endDate) {
    const startYear = Number(startMonth.slice(0, 4));
    const startIdx = Number(startMonth.slice(5, 7));
    const endYear = Number(endMonth.slice(0, 4));
    const endIdx = Number(endMonth.slice(5, 7));
    if (
      Number.isFinite(startYear) &&
      Number.isFinite(startIdx) &&
      Number.isFinite(endYear) &&
      Number.isFinite(endIdx)
    ) {
      return Math.max(1, (endYear - startYear) * 12 + (endIdx - startIdx) + 1);
    }
  }

  const startMs = Date.parse(startDate + "T12:00:00Z");
  const endMs = Date.parse(endDate + "T12:00:00Z");
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs)) return 1;
  const spanDays = Math.max(1, Math.round((endMs - startMs) / 86_400_000) + 1);
  if (spanDays <= 31) return 1;
  return Math.max(1, Math.round(spanDays / 30.4375));
}

const NO_BUDGETS: CategoryBudget[] = [];

export function BudgetPanel({
  overview,
  budgets: loadedBudgets,
  selectedCategory,
  taxonomy,
  onSelectCategory,
  onSaveBudgets,
  onOpenSettings,
}: BudgetPanelProps) {
  const rawHatchId = useId();
  const hatchId = "budget-hero-hatch-" + rawHatchId.replace(/[^a-zA-Z0-9_-]/g, "");

  const [editing, setEditing] = useState(false);
  const [draftRows, setDraftRows] = useState<DraftBudgetRow[]>([]);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [otherCategory, setOtherCategory] = useState("");

  const budgetsLoaded = loadedBudgets !== null;
  const budgets = loadedBudgets ?? NO_BUDGETS;
  const currency = overview.currency || "USD";
  const resolvedTaxonomy = useMemo(() => resolveTaxonomy(taxonomy), [taxonomy]);

  const startDate = overview.start_date || null;
  const endDate = overview.end_date || null;
  const monthCount = useMemo(
    () => computeBudgetMonthScale(startDate, endDate),
    [startDate, endDate],
  );

  const activeMonthKey = (startDate ?? overview.month ?? "").slice(0, 7);
  const monthPacePct = useMemo(() => {
    if (monthCount !== 1 || !activeMonthKey) return null;
    const today = todayIso();
    if (activeMonthKey !== today.slice(0, 7)) return null;
    const daysInMonth = Number(monthBounds(activeMonthKey).endDate.slice(8));
    if (!Number.isFinite(daysInMonth) || daysInMonth <= 0) return null;
    return Math.min(98, Math.max(2, Math.round((Number(today.slice(8)) / daysInMonth) * 100)));
  }, [monthCount, activeMonthKey]);

  const {
    rows,
    totalBudgetLimitCents,
    budgetedSpentCents,
    trackedBudgetCount,
    overLimitCount,
    activeCategoryCount,
  } = useMemo(() => {
    const spendMap = new Map<
      string,
      { spentCents: number; openCents: number; entryCount: number }
    >();
    let totalExpenseCents = 0;

    for (const entry of overview.entries) {
      if (entry.direction !== "expense") continue;
      const amountCents = Math.max(0, entryBaseCents(entry));
      if (amountCents === 0) continue;

      const isOpen =
        entry.status === "open" ||
        Boolean(entry.paid_on && endDate && entry.paid_on > endDate);
      const isPaidInPeriod = !isOpen && entry.status === "paid" && Boolean(entry.paid_on);
      const effectiveDate = isPaidInPeriod ? entry.paid_on : entry.issued_on;

      if (startDate && endDate) {
        if (!effectiveDate || effectiveDate < startDate || effectiveDate > endDate) {
          continue;
        }
      }

      const key = (entry.category ?? "").trim().toLowerCase() || "general";
      const existing = spendMap.get(key) ?? {
        spentCents: 0,
        openCents: 0,
        entryCount: 0,
      };
      existing.spentCents += amountCents;
      if (isOpen) {
        existing.openCents += amountCents;
      }
      existing.entryCount += 1;
      spendMap.set(key, existing);
      totalExpenseCents += amountCents;
    }

    const budgetMap = new Map<string, number>();
    for (const item of budgets) {
      const key = item.category.trim().toLowerCase();
      const baseLimitCents = toCents(item.monthly_limit);
      if (key && baseLimitCents > 0) {
        budgetMap.set(key, baseLimitCents * monthCount);
      }
    }

    const keys = new Set<string>([...budgetMap.keys(), ...spendMap.keys()]);
    const computedRows: BudgetRowData[] = [];
    let limitSum = 0;
    let budgetedSpentSum = 0;
    let overCount = 0;

    for (const key of keys) {
      const spend = spendMap.get(key) ?? {
        spentCents: 0,
        openCents: 0,
        entryCount: 0,
      };
      const limitCents = budgetMap.get(key) ?? null;
      const sharePct =
        totalExpenseCents > 0
          ? Math.max(1, Math.round((spend.spentCents / totalExpenseCents) * 100))
          : 0;

      let pct: number | null = null;
      let toneClass: BudgetRowData["toneClass"] = "share";

      if (limitCents !== null && limitCents > 0) {
        limitSum += limitCents;
        budgetedSpentSum += spend.spentCents;
        pct = Math.round((spend.spentCents / limitCents) * 100);
        if (spend.spentCents >= limitCents) {
          toneClass = "over";
          if (spend.spentCents > limitCents) overCount += 1;
        } else if (pct >= 75) {
          toneClass = "warn";
        } else {
          toneClass = "ok";
        }
      }

      computedRows.push({
        category: key,
        spentCents: spend.spentCents,
        openCents: spend.openCents,
        entryCount: spend.entryCount,
        limitCents,
        pct,
        sharePct,
        toneClass,
      });
    }

    computedRows.sort((a, b) => {
      const aBudgeted = a.limitCents !== null ? 1 : 0;
      const bBudgeted = b.limitCents !== null ? 1 : 0;
      if (aBudgeted !== bBudgeted) return bBudgeted - aBudgeted;

      if (a.pct !== null && b.pct !== null && a.pct !== b.pct) {
        return b.pct - a.pct;
      }
      if (a.spentCents !== b.spentCents) {
        return b.spentCents - a.spentCents;
      }
      if ((a.limitCents ?? 0) !== (b.limitCents ?? 0)) {
        return (b.limitCents ?? 0) - (a.limitCents ?? 0);
      }
      return a.category.localeCompare(b.category);
    });

    return {
      rows: computedRows,
      totalBudgetLimitCents: limitSum,
      budgetedSpentCents: budgetedSpentSum,
      trackedBudgetCount: budgetMap.size,
      overLimitCount: overCount,
      activeCategoryCount: spendMap.size,
    };
  }, [overview.entries, budgets, startDate, endDate, monthCount]);

  const hasChanges = useMemo(() => {
    if (draftRows.length !== budgets.length) return true;
    for (let i = 0; i < draftRows.length; i += 1) {
      const draft = draftRows[i];
      const orig = budgets[i];
      if (draft.category.trim().toLowerCase() !== orig.category.trim().toLowerCase()) {
        return true;
      }
      const dNorm = normalizeAmountInput(draft.monthly_limit) ?? draft.monthly_limit.trim();
      const oNorm = normalizeAmountInput(orig.monthly_limit) ?? orig.monthly_limit.trim();
      const dNum = dNorm ? Number(dNorm) : Number.NaN;
      const oNum = oNorm ? Number(oNorm) : Number.NaN;
      if (Number.isFinite(dNum) && Number.isFinite(oNum)) {
        if (Math.round(dNum * 100) !== Math.round(oNum * 100)) return true;
      } else if (dNorm !== oNorm) {
        return true;
      }
    }
    return false;
  }, [draftRows, budgets]);

  function openEditor() {
    if (!budgetsLoaded) return;
    setDraftRows(
      budgets.map((item) => ({
        category: item.category.trim().toLowerCase(),
        monthly_limit: item.monthly_limit,
      })),
    );
    setSaveError("");
    setOtherCategory("");
    setEditing(true);
  }

  function closeEditor() {
    if (saving) return;
    setEditing(false);
    setSaveError("");
    setOtherCategory("");
  }

  function handleAddCategory(categoryId: string) {
    const normalized = categoryId.trim().toLowerCase();
    if (!normalized) return;
    setDraftRows((prev) => {
      if (prev.some((row) => row.category === normalized)) return prev;
      return [...prev, { category: normalized, monthly_limit: "" }];
    });
    setSaveError("");
  }

  function handleUpdateLimit(categoryId: string, value: string) {
    setDraftRows((prev) =>
      prev.map((row) =>
        row.category === categoryId ? { ...row, monthly_limit: value } : row,
      ),
    );
    setSaveError("");
  }

  function handleRemoveRow(categoryId: string) {
    setDraftRows((prev) => prev.filter((row) => row.category !== categoryId));
    setSaveError("");
  }

  async function saveBudgets() {
    if (saving || !budgetsLoaded) return;
    setSaveError("");

    const payload: CategoryBudget[] = [];
    for (const row of draftRows) {
      const normalized = normalizeAmountInput(row.monthly_limit);
      const numeric = normalized ? Number(normalized) : Number.NaN;
      // Rounded the way the API rounds money in this currency, so the panel shows what is saved.
      const limit = normalized ? quantizeDecimal(normalized, currencyMinorUnits(currency)) : null;
      if (!Number.isFinite(numeric) || numeric <= 0 || limit === null || Number(limit) <= 0) {
        const meta = getCategoryMeta(row.category, "expense", resolvedTaxonomy);
        setSaveError(`Enter a positive monthly limit for ${meta.label}.`);
        return;
      }
      payload.push({
        category: row.category,
        monthly_limit: limit,
      });
    }

    setSaving(true);
    try {
      await onSaveBudgets(payload);
      setEditing(false);
      setOtherCategory("");
    } catch (error) {
      setSaveError(errorMessage(error));
    } finally {
      setSaving(false);
    }
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await saveBudgets();
  }

  const draftCategorySet = useMemo(
    () => new Set(draftRows.map((row) => row.category)),
    [draftRows],
  );

  const remainingCategoryOptions = useMemo<GlassSelectOption[]>(() => {
    const popularSet = new Set(POPULAR_BUDGET_CATEGORIES);
    const seen = new Set<string>();
    const options: GlassSelectOption[] = [];

    for (const main of resolvedTaxonomy) {
      if (main.group !== "expense") continue;

      if (!popularSet.has(main.id) && !draftCategorySet.has(main.id) && !seen.has(main.id)) {
        seen.add(main.id);
        options.push({
          value: main.id,
          label: main.label,
          hint: main.subcategories.length > 0 ? "Main category" : undefined,
          dotColor: TONE_DOT_COLOR[main.tone],
          icon: <CategoryIcon icon={main.icon} size={15} />,
        });
      }

      for (const sub of main.subcategories) {
        if (popularSet.has(sub.id) || draftCategorySet.has(sub.id) || seen.has(sub.id)) {
          continue;
        }
        seen.add(sub.id);
        const subMeta = getCategoryMeta(sub.id, "expense", resolvedTaxonomy);
        options.push({
          value: sub.id,
          label: subMeta.label,
          hint: main.label,
          dotColor: subMeta.dotColor,
          icon: <CategoryIcon icon={subMeta.icon} size={15} />,
        });
      }
    }

    for (const item of EXPENSE_CATEGORIES) {
      if (popularSet.has(item.id) || draftCategorySet.has(item.id) || seen.has(item.id)) {
        continue;
      }
      seen.add(item.id);
      const meta = getCategoryMeta(item.id, "expense", resolvedTaxonomy);
      options.push({
        value: item.id,
        label: meta.label,
        dotColor: meta.dotColor,
        icon: <CategoryIcon icon={meta.icon} size={15} />,
      });
    }

    return options;
  }, [draftCategorySet, resolvedTaxonomy]);

  const hasBudgets = totalBudgetLimitCents > 0;
  const usedPct = hasBudgets
    ? Math.round((budgetedSpentCents / totalBudgetLimitCents) * 100)
    : null;
  const clampedUsedPct = Math.min(100, Math.max(0, usedPct ?? 0));
  const remainingCents = totalBudgetLimitCents - budgetedSpentCents;
  const isOverTotalBudget = hasBudgets && budgetedSpentCents > totalBudgetLimitCents;
  const isMultiMonth = monthCount > 1;
  const scaledLabel = isMultiMonth ? `Scaled for ${monthCount} months` : null;
  const heroTotalParts = splitCurrencyOptical(formatCents(totalBudgetLimitCents, currency));

  const summaryBadgeText =
    totalBudgetLimitCents > 0
      ? `${formatCents(budgetedSpentCents, currency)} of ${formatCents(totalBudgetLimitCents, currency)} budgeted`
      : activeCategoryCount > 0
        ? activeCategoryCount === 1
          ? "1 active category"
          : `${activeCategoryCount} active categories`
        : "No limits set";

  return (
    <>
      <section className="kpi-deck budget-bento-deck" aria-label="Budget summary metrics">
        <div className="kpi-card is-hero is-budget-hero">
          <div className="kpi-card-top">
            <span className="kpi-label">
              {isMultiMonth ? `Total budget (${monthCount} mo)` : "Total monthly budget"}
            </span>
            <span
              className={
                "hero-status-pill " +
                (!hasBudgets ? "is-flat" : isOverTotalBudget ? "is-neg" : "is-pos")
              }
            >
              {hasBudgets && usedPct !== null ? `${usedPct}% used` : "No limits set"}
            </span>
          </div>
          <div className="kpi-hero-figure">
            {heroTotalParts.main}
            {heroTotalParts.cents && (
              <span className="kpi-figure-cents">{heroTotalParts.cents}</span>
            )}
          </div>
          <div
            className="hero-flow-track"
            role="progressbar"
            aria-label={
              isMultiMonth
                ? `Overall budget usage (${monthCount} months)`
                : "Overall monthly budget usage"
            }
            aria-valuenow={clampedUsedPct}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <svg
              className="hero-flow-stripes"
              width="100%"
              height="100%"
              preserveAspectRatio="none"
              aria-hidden="true"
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
            {hasBudgets && budgetedSpentCents > 0 ? (
              <div className="hero-flow-bars">
                <span
                  className={isOverTotalBudget ? "hero-flow-out" : "hero-flow-in"}
                  style={{
                    width: `${Math.max(6, clampedUsedPct)}%`,
                  }}
                />
              </div>
            ) : (
              <span className="hero-flow-empty" />
            )}
            {hasBudgets && monthPacePct !== null && (
              <span
                className="budget-pace-tick is-hero-tick"
                style={{ left: `${monthPacePct}%` }}
                title={`Month pace: ${monthPacePct}% elapsed`}
                aria-hidden="true"
              />
            )}
          </div>
          <p className="hero-foot-meta">
            {hasBudgets
              ? `${trackedBudgetCount} ${trackedBudgetCount === 1 ? "budget" : "budgets"} tracked · ${formatCents(budgetedSpentCents, currency)} spent${monthPacePct !== null ? ` · ${monthPacePct}% through month` : ""}${scaledLabel ? ` · ${scaledLabel}` : ""}`
              : activeCategoryCount > 0
                ? `${activeCategoryCount} active expense ${activeCategoryCount === 1 ? "category" : "categories"}`
                : "Set category limits below to track pace"}
          </p>
        </div>

        <div className="kpi-card is-outflow is-budget-spend">
          <div className="kpi-card-top">
            <span className="kpi-label">Budgeted spend</span>
            <span className="kpi-icon-badge is-out" aria-hidden="true">
              <BudgetsNavIcon size={15} />
            </span>
          </div>
          <div className="kpi-figure is-out">
            {formatCents(budgetedSpentCents, currency)}
          </div>
          <p className="kpi-caption">
            {trackedBudgetCount > 0
              ? `Across ${trackedBudgetCount} tracked ${trackedBudgetCount === 1 ? "budget" : "budgets"}`
              : "No tracked budgets yet"}
          </p>
        </div>

        <div
          className={
            "kpi-card is-budget-room " +
            (isOverTotalBudget ? "is-outflow is-over-budget" : "is-inflow")
          }
        >
          <div className="kpi-card-top">
            <span className="kpi-label">Remaining room</span>
            <span
              className={
                "kpi-icon-badge " + (isOverTotalBudget ? "is-out is-over-budget" : "is-in")
              }
              aria-hidden="true"
            >
              {isOverTotalBudget ? (
                <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
                  <path
                    d="M4.5 4.5 11.5 11.5M11.5 11.5H6.25M11.5 11.5V6.25"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              ) : (
                <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
                  <path
                    d="M4.5 11.5 11.5 4.5M11.5 4.5H6.25M11.5 4.5v5.25"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              )}
            </span>
          </div>
          <div
            className={"kpi-figure " + (isOverTotalBudget ? "is-over-budget" : "is-in")}
            style={isOverTotalBudget ? { color: "var(--expense)" } : undefined}
          >
            {isOverTotalBudget
              ? `−${formatCents(Math.abs(remainingCents), currency)}`
              : formatCents(Math.max(0, remainingCents), currency)}
          </div>
          <p className="kpi-caption">
            {!hasBudgets
              ? "Set limits to track remaining room"
              : isOverTotalBudget
                ? `${formatCents(Math.abs(remainingCents), currency)} over ${isMultiMonth ? `${monthCount}-month` : "monthly"} budget`
                : remainingCents === 0
                  ? `${isMultiMonth ? "Period" : "Monthly"} budget fully allocated`
                  : `${Math.max(0, 100 - clampedUsedPct)}% of ${isMultiMonth ? `${monthCount}-month` : "monthly"} budget left`}
          </p>
        </div>

        <div
          className={
            "kpi-card is-unpaid is-budget-health" +
            (overLimitCount > 0 ? " is-over-budget" : "")
          }
        >
          <div className="kpi-card-top">
            <span className="kpi-label">Budget health</span>
            <span
              className={
                "kpi-icon-badge " + (overLimitCount > 0 ? "is-out is-over-budget" : "is-in")
              }
              aria-hidden="true"
            >
              {overLimitCount > 0 ? (
                <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
                  <path
                    d="M8 2.5 14 13H2L8 2.5Z"
                    stroke="currentColor"
                    strokeWidth="1.6"
                    strokeLinejoin="round"
                  />
                  <path
                    d="M8 6.4v2.9"
                    stroke="currentColor"
                    strokeWidth="1.6"
                    strokeLinecap="round"
                  />
                  <circle cx="8" cy="11.2" r="0.8" fill="currentColor" />
                </svg>
              ) : (
                <CheckCircleIcon size={15} />
              )}
            </span>
          </div>
          <div
            className={
              "kpi-figure " + (overLimitCount > 0 ? "is-over-budget" : "is-budget-ok")
            }
            style={overLimitCount > 0 ? { color: "var(--expense)" } : undefined}
          >
            {overLimitCount === 0 ? "All on track" : `${overLimitCount} over limit`}
          </div>
          <p className="kpi-caption">
            {activeCategoryCount === 0
              ? "No active expense categories"
              : activeCategoryCount === 1
                ? "1 active expense category"
                : `${activeCategoryCount} active expense categories`}
          </p>
        </div>
      </section>

      <section className="card budget-card" aria-labelledby="budgets-heading">
      <div className="budget-header-block">
        <div className="card-head budget-card-head">
          <h2 id="budgets-heading">Category budgets</h2>

          <div className="budget-head-actions">
            {!editing ? (
              <button
                type="button"
                className="btn-compact btn-compact-secondary"
                disabled={!budgetsLoaded}
                onClick={openEditor}
              >
                Manage budgets
              </button>
            ) : (
              <button
                type="button"
                className="btn-compact btn-compact-secondary"
                disabled={saving}
                onClick={() => {
                  if (hasChanges) {
                    void saveBudgets();
                  } else {
                    closeEditor();
                  }
                }}
              >
                {saving ? "Saving…" : "Done"}
              </button>
            )}
          </div>
        </div>

        <div className="budget-sub-row">
          <span className="count-pill budget-summary-pill">{summaryBadgeText}</span>
          {!editing && scaledLabel && hasBudgets && (
            <span className="count-pill budget-summary-pill">{scaledLabel}</span>
          )}
          {!editing && overLimitCount > 0 && (
            <span className="budget-over-pill">
              {overLimitCount === 1 ? "1 over limit" : `${overLimitCount} over limit`}
            </span>
          )}
        </div>
      </div>

      {editing ? (
        <form
          className="budget-editor"
          onSubmit={handleSave}
          aria-label="Manage monthly category budgets"
        >
          <div className="budget-quick-section">
            <div className="budget-quick-head">
              <span className="budget-quick-label">Quick add category</span>
              {onOpenSettings && (
                <button
                  type="button"
                  className="budget-settings-link"
                  disabled={saving}
                  onClick={onOpenSettings}
                >
                  <SettingsNavIcon size={13} />
                  <span>Configure categories in Settings</span>
                </button>
              )}
            </div>
            <div className="budget-quick-add" role="group" aria-label="Popular budget categories">
              {POPULAR_BUDGET_CATEGORIES.map((categoryId) => {
                const meta = getCategoryMeta(categoryId, "expense", resolvedTaxonomy);
                const isAdded = draftCategorySet.has(categoryId);
                return (
                  <button
                    key={categoryId}
                    type="button"
                    className={"budget-quick-chip" + (isAdded ? " is-added" : "")}
                    aria-pressed={isAdded}
                    disabled={saving || isAdded}
                    onClick={() => handleAddCategory(categoryId)}
                  >
                    <CategoryIcon icon={meta.icon} size={14} />
                    <span>{meta.label}</span>
                    {!isAdded && (
                      <span className="budget-quick-plus" aria-hidden="true">
                        +
                      </span>
                    )}
                  </button>
                );
              })}
            </div>

            {remainingCategoryOptions.length > 0 && (
              <div className="budget-other-wrap">
                <GlassSelect
                  className="budget-other-select"
                  ariaLabel="Add another expense category"
                  value={otherCategory}
                  options={remainingCategoryOptions}
                  placeholder="Add another category…"
                  disabled={saving}
                  onChange={(value) => {
                    if (value) {
                      handleAddCategory(value);
                      setOtherCategory("");
                    }
                  }}
                />
              </div>
            )}
          </div>

          {saveError && (
            <p className="msg-error" role="alert">
              {saveError}
            </p>
          )}

          {draftRows.length === 0 ? (
            <p className="budget-editor-empty">
              Pick a category above to set a monthly limit, or save to clear all budgets.
            </p>
          ) : (
            <div className="budget-edit-list" role="list" aria-label="Configured monthly limits">
              {draftRows.map((row) => {
                const meta = getCategoryMeta(row.category, "expense", resolvedTaxonomy);
                return (
                  <div key={row.category} className="budget-edit-row" role="listitem">
                    <div className="budget-edit-ident">
                      <span
                        className={"cat-avatar budget-cat-avatar " + meta.tone}
                        aria-hidden="true"
                      >
                        <CategoryIcon icon={meta.icon} size={16} />
                      </span>
                      <span className="budget-edit-name">{meta.label}</span>
                    </div>

                    <div className="budget-edit-controls">
                      <div className="budget-limit-input-wrap">
                        <span className="budget-currency-tag" aria-hidden="true">
                          {currency}
                        </span>
                        <input
                          id={`budget-limit-${row.category}`}
                          name={`budget-limit-${row.category}`}
                          type="text"
                          inputMode="decimal"
                          className="budget-limit-input"
                          aria-label={`Monthly limit for ${meta.label}`}
                          placeholder="0.00"
                          value={row.monthly_limit}
                          disabled={saving}
                          onChange={(event) =>
                            handleUpdateLimit(row.category, event.target.value)
                          }
                        />
                      </div>
                      <button
                        type="button"
                        className="budget-remove-btn"
                        aria-label={`Remove ${meta.label} budget`}
                        disabled={saving}
                        onClick={() => handleRemoveRow(row.category)}
                      >
                        ×
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          <div className="budget-editor-actions">
            <button type="submit" className="btn btn-dark" disabled={saving}>
              {saving ? "Saving…" : "Save budgets"}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={saving}
              onClick={closeEditor}
            >
              Cancel
            </button>
          </div>
        </form>
      ) : rows.length === 0 ? (
        <div className="budget-empty">
          <p>
            Set monthly limits for categories like Groceries, Fuel, or Dining to track what you
            have left.
          </p>
          <button
            type="button"
            className="btn-compact btn-compact-brand"
            disabled={!budgetsLoaded}
            onClick={openEditor}
          >
            Set up budgets
          </button>
        </div>
      ) : (
        <ul className="budget-list" aria-label="Spending by category">
          {rows.map((row) => {
            const meta = getCategoryMeta(row.category, "expense", resolvedTaxonomy);
            const isSelected = selectedCategory?.toLowerCase() === row.category;

            const barWidth =
              row.limitCents !== null && row.pct !== null
                ? Math.min(100, row.spentCents > 0 ? Math.max(4, row.pct) : 0)
                : Math.min(100, Math.max(4, row.sharePct));

            let statusText: string;
            let statusClass: string;
            if (row.limitCents !== null) {
              const diff = row.limitCents - row.spentCents;
              if (diff < 0) {
                statusText = `${formatCents(Math.abs(diff), currency)} over`;
                statusClass = "is-over";
              } else if (diff === 0) {
                statusText = "Limit reached";
                statusClass = "is-over";
              } else if (row.toneClass === "warn") {
                statusText = `${formatCents(diff, currency)} left`;
                statusClass = "is-warn";
              } else {
                statusText = `${formatCents(diff, currency)} left`;
                statusClass = "is-ok";
              }
            } else {
              statusText = `${row.sharePct}% of spend`;
              statusClass = "is-unbudgeted";
            }

            const countText =
              row.entryCount === 0
                ? "No spend yet"
                : row.entryCount === 1
                  ? "1 entry"
                  : `${row.entryCount} entries`;

            const subtitleText =
              row.openCents > 0
                ? `${countText} · ${formatCents(row.openCents, currency)} open`
                : countText;

            return (
              <li key={row.category} className="budget-row-item">
                <button
                  type="button"
                  className={
                    "budget-row" +
                    (isSelected ? " is-selected" : "") +
                    " is-" +
                    row.toneClass
                  }
                  aria-pressed={isSelected}
                  onClick={() => onSelectCategory(isSelected ? null : row.category)}
                >
                  <div className="budget-row-top">
                    <div className="budget-row-ident">
                      <span
                        className={"cat-avatar budget-cat-avatar " + meta.tone}
                        aria-hidden="true"
                      >
                        <CategoryIcon icon={meta.icon} size={17} />
                      </span>
                      <div className="budget-row-meta">
                        <span className="budget-cat-name">{meta.label}</span>
                        <span className="budget-cat-count">{subtitleText}</span>
                      </div>
                    </div>

                    <div className="budget-row-figures">
                      <span className="budget-amounts">
                        <span className="budget-spent">
                          {formatCents(row.spentCents, currency)}
                        </span>
                        <span className="budget-limit">
                          {row.limitCents !== null
                            ? ` / ${formatCents(row.limitCents, currency)}`
                            : " · No limit"}
                        </span>
                      </span>
                      <span className={"budget-status-badge " + statusClass}>
                        {statusText}
                      </span>
                    </div>
                  </div>

                  <div
                    className="budget-bar-track"
                    role="progressbar"
                    aria-label={`${meta.label} budget usage`}
                    aria-valuenow={Math.min(100, Math.max(0, row.pct ?? row.sharePct))}
                    aria-valuemin={0}
                    aria-valuemax={100}
                  >
                    <span
                      className={"budget-bar-fill is-" + row.toneClass}
                      style={{
                        width: `${barWidth}%`,
                        ...(row.toneClass === "share"
                          ? { backgroundColor: meta.dotColor }
                          : undefined),
                      }}
                    />
                    {row.limitCents !== null && monthPacePct !== null && (
                      <span
                        className="budget-pace-tick"
                        style={{ left: `${monthPacePct}%` }}
                        title={`Month pace: ${monthPacePct}% elapsed`}
                        aria-hidden="true"
                      />
                    )}
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      </section>
    </>
  );
}

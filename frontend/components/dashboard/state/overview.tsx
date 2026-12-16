"use client";

import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import {
  api,
  entryBaseCents,
  errorMessage,
  getErrorStatus,
  localMonth,
  monthLabel,
  netCash,
  overviewQuery,
  periodBounds,
  syncLedgerClock,
  toCents,
  totalUnpaid,
  type Overview,
  type PeriodSelection,
  type WorkspaceMeta,
} from "@/lib/ledger";
import { useToast } from "../../toast";
import { useFxRates } from "../../use-fx-rates";
import { isPaidInPeriod, monthPattern } from "../helpers";
import type { KpiStats } from "../types";
import { createWorkspaceContext } from "./context";
import { useWorkspaceRoute } from "./route";
import { useWorkspaceSync } from "./sync";

export type OverviewState = {
  meta: WorkspaceMeta | null;
  reloadMeta: () => void;
  fxRates: Record<string, number> | undefined;
  period: PeriodSelection;
  month: string;
  monthValid: boolean;
  bounds: ReturnType<typeof periodBounds> | null;
  currentOverview: Overview | null;
  overviewError: string;
  overviewErrorStatus: number | null;
  retryOverview: () => void;
  activeCurrency: string;
  activeStartDate: string;
  activeEndDate: string;
  activePeriodLabel: string;
  net: ReturnType<typeof netCash> | null;
  unpaid: ReturnType<typeof totalUnpaid> | null;
  kpiStats: KpiStats | null;
  /** Once the user picks a period, saving an entry no longer moves the view to its month. */
  userChangedMonth: boolean;
  /** A month the latest save landed in, offered as a shortcut. */
  jumpMonth: string | null;
  setJumpMonth: (month: string | null) => void;
  /** A period the user picked. */
  changePeriod: (next: PeriodSelection) => void;
  selectMonth: (month: string) => void;
  /** Moves to a month for the user, without counting as their choice. */
  showMonth: (month: string) => void;
};

const [OverviewContext, useOverview] = createWorkspaceContext<OverviewState>("Overview");
export { useOverview };

function computeKpiStats(overview: Overview, endDate: string, month: string): KpiStats {
  let inflowCount = 0;
  let expenseCount = 0;
  let expenseCentsSum = 0;
  let openCount = 0;
  for (const entry of overview.entries) {
    if (!isPaidInPeriod(entry, endDate, month)) {
      openCount += 1;
    } else if (entry.direction === "income") {
      inflowCount += 1;
    } else {
      expenseCount += 1;
      expenseCentsSum += Math.max(0, entryBaseCents(entry));
    }
  }
  const incomeCents = Math.max(0, toCents(overview.income));
  const expenseCents = Math.max(0, toCents(overview.expenses));
  const flowTotal = incomeCents + expenseCents;
  const inflowRatio = flowTotal > 0 ? Math.round((incomeCents / flowTotal) * 100) : 0;
  return {
    inflowCount,
    expenseCount,
    openCount,
    avgExpenseCents: expenseCount > 0 ? Math.round(expenseCentsSum / expenseCount) : 0,
    savingsRate:
      incomeCents > 0 ? Math.round(((incomeCents - expenseCents) / incomeCents) * 100) : null,
    inflowRatio,
    outflowRatio: flowTotal > 0 ? 100 - inflowRatio : 0,
    flowTotal,
  };
}

export type OverviewProviderProps = {
  /** The month the server rendered with, so hydration agrees until the ledger's date is known. */
  initialMonth: string;
  userChangedMonth: boolean;
  onUserChangedMonth: () => void;
  children: ReactNode;
};

export function OverviewProvider({
  initialMonth,
  userChangedMonth,
  onUserChangedMonth,
  children,
}: OverviewProviderProps) {
  const { toast } = useToast();
  const { ready, refreshKey } = useWorkspaceSync();
  const { periodParam, replaceQuery } = useWorkspaceRoute();
  const fxRates = useFxRates();

  const [meta, setMeta] = useState<WorkspaceMeta | null>(null);
  const [metaVersion, setMetaVersion] = useState(0);
  // Read at fixed points only (mount and each /meta answer), so an open dashboard never moves
  // to a new month on its own.
  const [defaultMonth, setDefaultMonth] = useState(initialMonth);
  const [jumpMonth, setJumpMonth] = useState<string | null>(null);

  const [overviewState, setOverviewState] = useState<{ query: string; data: Overview } | null>(
    null,
  );
  const [overviewError, setOverviewError] = useState("");
  const [overviewErrorStatus, setOverviewErrorStatus] = useState<number | null>(null);
  const [overviewVersion, setOverviewVersion] = useState(0);

  useEffect(() => {
    if (!ready) return;
    const controller = new AbortController();
    const requestedAt = new Date();
    api<WorkspaceMeta>("/meta", { signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return;
        syncLedgerClock(data.today, data.timezone, requestedAt);
        setDefaultMonth(localMonth());
        setMeta(data);
      })
      .catch((reason) => {
        if (controller.signal.aborted) return;
        toast({
          tone: "warning",
          title: "Workspace details unavailable",
          description: errorMessage(reason),
        });
      });
    return () => controller.abort();
  }, [ready, refreshKey, metaVersion, toast]);

  const period = useMemo<PeriodSelection>(
    () => periodParam ?? { mode: "month", month: defaultMonth },
    [periodParam, defaultMonth],
  );
  const month =
    period.mode === "month"
      ? period.month
      : period.mode === "months"
        ? period.endMonth
        : period.endDate.slice(0, 7);
  const bounds = useMemo(() => (month ? periodBounds(period) : null), [period, month]);
  const activeQuery = useMemo(() => (month ? overviewQuery(period) : ""), [period, month]);

  useEffect(() => {
    if (!ready || !activeQuery) return;
    const controller = new AbortController();
    setOverviewError("");
    setOverviewErrorStatus(null);
    api<Overview>(activeQuery, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setOverviewState({ query: activeQuery, data });
      })
      .catch((reason) => {
        if (controller.signal.aborted) return;
        setOverviewError(errorMessage(reason));
        setOverviewErrorStatus(getErrorStatus(reason));
      });
    return () => controller.abort();
  }, [ready, activeQuery, refreshKey, overviewVersion]);

  const currentOverview = overviewState?.query === activeQuery ? overviewState.data : null;
  const activeCurrency = currentOverview?.currency ?? meta?.currency ?? "USD";
  const activeEndDate = bounds?.endDate ?? currentOverview?.end_date ?? "";
  const activeStartDate = bounds?.startDate ?? currentOverview?.start_date ?? "";
  const activePeriodLabel =
    bounds?.label ?? currentOverview?.range_label ?? (month ? monthLabel(month) : "");

  const kpiStats = useMemo(
    () => (currentOverview ? computeKpiStats(currentOverview, activeEndDate, month) : null),
    [currentOverview, activeEndDate, month],
  );
  const net = useMemo(
    () =>
      currentOverview
        ? netCash(currentOverview.income, currentOverview.expenses, currentOverview.currency)
        : null,
    [currentOverview],
  );
  const unpaid = useMemo(
    () =>
      currentOverview
        ? totalUnpaid(
            currentOverview.open_income,
            currentOverview.open_expenses,
            currentOverview.currency,
          )
        : null,
    [currentOverview],
  );

  const changePeriod = useCallback(
    (next: PeriodSelection) => {
      setJumpMonth(null);
      onUserChangedMonth();
      replaceQuery({ period: next, category: null });
    },
    [onUserChangedMonth, replaceQuery],
  );
  const selectMonth = useCallback(
    (next: string) => {
      if (monthPattern.test(next)) changePeriod({ mode: "month", month: next });
    },
    [changePeriod],
  );
  const showMonth = useCallback(
    (next: string) => replaceQuery({ period: { mode: "month", month: next } }),
    [replaceQuery],
  );
  const reloadMeta = useCallback(() => setMetaVersion((v) => v + 1), []);
  const retryOverview = useCallback(() => setOverviewVersion((v) => v + 1), []);

  const value = useMemo<OverviewState>(
    () => ({
      meta,
      reloadMeta,
      fxRates,
      period,
      month,
      monthValid: monthPattern.test(month),
      bounds,
      currentOverview,
      overviewError,
      overviewErrorStatus,
      retryOverview,
      activeCurrency,
      activeStartDate,
      activeEndDate,
      activePeriodLabel,
      net,
      unpaid,
      kpiStats,
      userChangedMonth,
      jumpMonth,
      setJumpMonth,
      changePeriod,
      selectMonth,
      showMonth,
    }),
    [
      meta,
      reloadMeta,
      fxRates,
      period,
      month,
      bounds,
      currentOverview,
      overviewError,
      overviewErrorStatus,
      retryOverview,
      activeCurrency,
      activeStartDate,
      activeEndDate,
      activePeriodLabel,
      net,
      unpaid,
      kpiStats,
      userChangedMonth,
      jumpMonth,
      changePeriod,
      selectMonth,
      showMonth,
    ],
  );
  return <OverviewContext value={value}>{children}</OverviewContext>;
}

import {
  TONE_DOT_COLOR,
  getCategoryMeta,
  getMainCategoryFor,
  type CategoryIconKey,
  type CategoryMainItem,
  type CategoryTone,
} from "@/lib/categories";
import {
  entryBaseCents,
  formatCents,
  monthBounds,
  monthLabel,
  netCash,
  shiftMonth,
  shortDate,
  toCents,
  type Overview,
} from "@/lib/ledger";
import { currencyMinorUnits } from "@/lib/money";
import type {
  AnalyticsInsights,
  CashFlowBucket,
  CashFlowPlot,
  CategoryDirectionFilter,
  CategoryGroupBy,
  CategorySlice,
  DirectionCounts,
  DonutArc,
  PlotPoint,
  SplitPercentages,
  SplitStats,
} from "./types";

export const COLOR_INFLOW = "var(--chart-inflow, #84cc16)";
export const COLOR_OUTFLOW = "var(--chart-outflow, #f87171)";
export const COLOR_OPEN = "var(--chart-open, #fbbf24)";
export const COLOR_NET = "var(--chart-net, #9ad929)";

export const DOT_INFLOW = "var(--dot-moss, #4d7c0f)";
export const DOT_OUTFLOW = "var(--dot-rose, #be123c)";
export const DOT_OPEN = "var(--dot-ochre, #b45309)";

export const VIEW_W = 680;
export const VIEW_H = 264;
export const PAD_LEFT = 64;
export const PAD_RIGHT = 20;
export const PAD_TOP = 24;
export const PAD_BOTTOM = 36;
export const PLOT_W = VIEW_W - PAD_LEFT - PAD_RIGHT;
export const PLOT_H = VIEW_H - PAD_TOP - PAD_BOTTOM;

export const DONUT_VIEW_SIZE = 220;
export const DONUT_CENTER = DONUT_VIEW_SIZE / 2;
export const DONUT_RADIUS = 82;
export const DONUT_CIRCUMFERENCE = 2 * Math.PI * DONUT_RADIUS;
export const DONUT_STROKE_BASE = 24;
export const DONUT_STROKE_ACTIVE = 29;
export const DONUT_MAX_NAMED_SLICES = 7;
export const OTHER_SLICE_KEY = "__other__";
export const DEFAULT_VISIBLE_CATS = 6;

export const MINERAL_DONUT_PALETTE: readonly string[] = [
  "var(--donut-moss, #6ea81a)",
  "var(--donut-terracotta, #c95a2b)",
  "var(--donut-ochre, #d99116)",
  "var(--donut-sage, #4c8c69)",
  "var(--donut-rose, #c8425e)",
  "var(--donut-fjord, #4a7c8c)",
  "var(--donut-bronze, #9c6f34)",
  "var(--donut-sand, #b39558)",
];

export const TONE_PREFERRED_DONUT_COLOR: Partial<Record<CategoryTone, string>> = {
  "cat-tone-emerald": "var(--donut-moss, #6ea81a)",
  "cat-tone-mint": "var(--donut-moss, #6ea81a)",
  "cat-tone-forest": "var(--donut-sage, #4c8c69)",
  "cat-tone-teal": "var(--donut-sage, #4c8c69)",
  "cat-tone-apricot": "var(--donut-terracotta, #c95a2b)",
  "cat-tone-coral": "var(--donut-terracotta, #c95a2b)",
  "cat-tone-amber": "var(--donut-ochre, #d99116)",
  "cat-tone-honey": "var(--donut-bronze, #9c6f34)",
  "cat-tone-rose": "var(--donut-rose, #c8425e)",
  "cat-tone-cyan": "var(--donut-fjord, #4a7c8c)",
  "cat-tone-sky": "var(--donut-fjord, #4a7c8c)",
  "cat-tone-cobalt": "var(--donut-fjord, #4a7c8c)",
};

export function spanDaysBetween(startIso: string, endIso: string): number {
  const startMs = Date.parse(startIso + "T12:00:00Z");
  const endMs = Date.parse(endIso + "T12:00:00Z");
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs)) return 30;
  return Math.max(1, Math.round((endMs - startMs) / 86_400_000) + 1);
}

export function resolvePeriodBounds(
  month: string,
  overviewStart: string | null | undefined,
  overviewEnd: string | null | undefined,
  startDate: string,
  endDate: string,
): { resolvedStart: string; resolvedEnd: string; spanDays: number } {
  const fallback = monthBounds(month);
  const resolvedStart = startDate || overviewStart || fallback.startDate;
  const resolvedEnd = endDate || overviewEnd || fallback.endDate;
  return {
    resolvedStart,
    resolvedEnd,
    spanDays: spanDaysBetween(resolvedStart, resolvedEnd),
  };
}

export function formatFullDay(iso: string): string {
  const date = new Date(iso + "T12:00:00Z");
  if (!Number.isFinite(date.getTime())) return iso;
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "2-digit",
    year: "numeric",
    timeZone: "UTC",
  }).format(date);
}

export function formatShortMonthTick(month: string, multiYear: boolean): string {
  const date = new Date(month + "-01T12:00:00Z");
  if (!Number.isFinite(date.getTime())) return month;
  return new Intl.DateTimeFormat("en", {
    month: "short",
    ...(multiYear ? { year: "2-digit" } : {}),
    timeZone: "UTC",
  }).format(date);
}

export function formatAxisCurrency(
  cents: number,
  currency: string,
  showDecimals = false,
): string {
  const amount = cents / 100;
  if (!/^[A-Z]{3}$/.test(currency)) {
    return `${showDecimals ? amount.toFixed(2) : Math.round(amount)} ${currency}`;
  }
  const digits = showDecimals ? currencyMinorUnits(currency) : 0;
  try {
    return new Intl.NumberFormat("en", {
      style: "currency",
      currency,
      notation: Math.abs(amount) >= 1000 ? "compact" : "standard",
      minimumFractionDigits: Math.abs(amount) < 1000 ? digits : 0,
      maximumFractionDigits: Math.abs(amount) >= 1000 ? 1 : digits,
    }).format(amount);
  } catch {
    return formatCents(cents, currency);
  }
}

export function formatSignedCents(cents: number, currency: string): string {
  if (cents > 0) return "+" + formatCents(cents, currency);
  if (cents < 0) return "−" + formatCents(Math.abs(cents), currency);
  return formatCents(0, currency);
}

export function niceStep(range: number, targetTicks: number): number {
  if (range <= 0) return 10000;
  const rough = range / Math.max(1, targetTicks);
  const exponent = Math.floor(Math.log10(rough));
  const power = Math.pow(10, exponent);
  const fraction = rough / power;
  let niceFraction = 1;
  if (fraction <= 1) niceFraction = 1;
  else if (fraction <= 2) niceFraction = 2;
  else if (fraction <= 2.5) niceFraction = 2.5;
  else if (fraction <= 5) niceFraction = 5;
  else niceFraction = 10;
  return niceFraction * power;
}

export function buildSmoothSplinePath(points: PlotPoint[]): string {
  if (points.length === 0) return "";
  if (points.length === 1) {
    return `M ${points[0].x.toFixed(1)} ${points[0].y.toFixed(1)}`;
  }
  if (points.length === 2) {
    return `M ${points[0].x.toFixed(1)} ${points[0].y.toFixed(1)} L ${points[1].x.toFixed(1)} ${points[1].y.toFixed(1)}`;
  }

  const n = points.length;
  const dx: number[] = [];
  const dy: number[] = [];
  const slopes: number[] = [];

  for (let i = 0; i < n - 1; i += 1) {
    const segDx = points[i + 1].x - points[i].x;
    const segDy = points[i + 1].y - points[i].y;
    dx.push(segDx);
    dy.push(segDy);
    slopes.push(segDx !== 0 ? segDy / segDx : 0);
  }

  const tangents: number[] = new Array(n).fill(0);
  tangents[0] = slopes[0];
  tangents[n - 1] = slopes[n - 2];

  for (let i = 1; i < n - 1; i += 1) {
    const prev = slopes[i - 1];
    const next = slopes[i];
    if (prev * next <= 0) {
      tangents[i] = 0;
    } else {
      const w1 = 2 * dx[i] + dx[i - 1];
      const w2 = dx[i] + 2 * dx[i - 1];
      tangents[i] = (w1 + w2) / (w1 / prev + w2 / next);
    }
  }

  let path = `M ${points[0].x.toFixed(1)} ${points[0].y.toFixed(1)}`;
  for (let i = 0; i < n - 1; i += 1) {
    const p0 = points[i];
    const p1 = points[i + 1];
    const h = dx[i] / 3;
    const cp1x = p0.x + h;
    const cp1y = p0.y + tangents[i] * h;
    const cp2x = p1.x - h;
    const cp2y = p1.y - tangents[i + 1] * h;
    path += ` C ${cp1x.toFixed(1)} ${cp1y.toFixed(1)}, ${cp2x.toFixed(1)} ${cp2y.toFixed(1)}, ${p1.x.toFixed(1)} ${p1.y.toFixed(1)}`;
  }
  return path;
}

export function enumerateMonths(startMonth: string, endMonth: string): string[] {
  const result: string[] = [];
  let cursor = startMonth;
  let guard = 0;
  while (cursor <= endMonth && guard < 36) {
    result.push(cursor);
    const next = shiftMonth(cursor, 1);
    if (next === cursor) break;
    cursor = next;
    guard += 1;
  }
  return result;
}

export function countEntryDirections(entries: Overview["entries"]): DirectionCounts {
  let expense = 0;
  let income = 0;
  for (const entry of entries) {
    if (entry.direction === "income") income += 1;
    else if (entry.direction === "expense") expense += 1;
  }
  return { expense, income, all: entries.length };
}

export function aggregateCashFlowAndSplit(params: {
  entries: Overview["entries"];
  income: string;
  expenses: string;
  openIncome: string;
  openExpenses: string;
  currency: string;
  resolvedStart: string;
  resolvedEnd: string;
  spanDays: number;
  activeTaxonomy: readonly CategoryMainItem[];
}): {
  cashFlowBuckets: CashFlowBucket[];
  insights: AnalyticsInsights;
  splitStats: SplitStats;
} {
  const {
    entries,
    income,
    expenses,
    openIncome,
    openExpenses,
    currency,
    resolvedStart,
    resolvedEnd,
    spanDays,
    activeTaxonomy,
  } = params;

  const isMonthly = spanDays > 45;
  const bucketMap = new Map<
    string,
    { inflowCents: number; outflowCents: number; openCents: number; count: number }
  >();

  const catMap = new Map<
    string,
    {
      key: string;
      label: string;
      dotColor: string;
      expenseCents: number;
      totalCents: number;
    }
  >();

  let totalVolumeCents = 0;
  let totalExpenseCents = 0;
  let settledEntryCount = 0;
  let openEntryCount = 0;
  let settledIncomeCount = 0;
  let settledExpenseCount = 0;

  for (const entry of entries) {
    const amountCents = Math.max(0, entryBaseCents(entry));
    totalVolumeCents += amountCents;

    const isOpen =
      entry.status === "open" ||
      Boolean(entry.paid_on && resolvedEnd && entry.paid_on > resolvedEnd);
    if (isOpen) {
      openEntryCount += 1;
    } else {
      settledEntryCount += 1;
      if (entry.direction === "income") settledIncomeCount += 1;
      else if (entry.direction === "expense") settledExpenseCount += 1;
    }
    if (entry.direction === "expense") {
      totalExpenseCents += amountCents;
    }

    const rawDate =
      (!isOpen && entry.paid_on ? entry.paid_on : entry.issued_on) ?? resolvedStart;
    const bucketKey = isMonthly ? rawDate.slice(0, 7) : rawDate.slice(0, 10);
    const b = bucketMap.get(bucketKey) ?? {
      inflowCents: 0,
      outflowCents: 0,
      openCents: 0,
      count: 0,
    };
    if (isOpen) {
      b.openCents += amountCents;
    } else if (entry.direction === "income") {
      b.inflowCents += amountCents;
    } else {
      b.outflowCents += amountCents;
    }
    b.count += 1;
    bucketMap.set(bucketKey, b);

    const meta = getCategoryMeta(entry.category, entry.direction, activeTaxonomy);
    const catKey = (entry.category ?? "").trim().toLowerCase() || meta.id;
    const c = catMap.get(catKey) ?? {
      key: catKey,
      label: meta.label,
      dotColor: meta.dotColor,
      expenseCents: 0,
      totalCents: 0,
    };
    c.totalCents += amountCents;
    if (entry.direction === "expense") {
      c.expenseCents += amountCents;
    }
    catMap.set(catKey, c);
  }

  let orderedKeys: string[];
  const multiYear = resolvedStart.slice(0, 4) !== resolvedEnd.slice(0, 4);
  if (isMonthly) {
    const startMonth = resolvedStart.slice(0, 7);
    const endMonth = resolvedEnd.slice(0, 7);
    const rangeMonths = enumerateMonths(startMonth, endMonth);
    const keySet = new Set([...rangeMonths, ...bucketMap.keys()]);
    orderedKeys = Array.from(keySet).sort();
    if (orderedKeys.length > 24) {
      orderedKeys = Array.from(bucketMap.keys()).sort();
    }
  } else {
    orderedKeys = Array.from(bucketMap.keys()).sort();
  }

  let runningNet = 0;
  const computedBuckets: CashFlowBucket[] = orderedKeys.map((key) => {
    const item = bucketMap.get(key) ?? {
      inflowCents: 0,
      outflowCents: 0,
      openCents: 0,
      count: 0,
    };
    const netCents = item.inflowCents - item.outflowCents;
    runningNet += netCents;
    return {
      key,
      axisLabel: isMonthly ? formatShortMonthTick(key, multiYear) : shortDate(key),
      fullLabel: isMonthly ? monthLabel(key) : formatFullDay(key),
      inflowCents: item.inflowCents,
      outflowCents: item.outflowCents,
      openCents: item.openCents,
      netCents,
      cumulativeNetCents: runningNet,
      count: item.count,
    };
  });

  const sortedExpenseCats = Array.from(catMap.values())
    .filter((item) => item.expenseCents > 0)
    .sort((a, b) => b.expenseCents - a.expenseCents || a.label.localeCompare(b.label));
  const sortedAllCats = Array.from(catMap.values()).sort(
    (a, b) => b.totalCents - a.totalCents || a.label.localeCompare(b.label),
  );
  const topExpenseCat = sortedExpenseCats[0]
    ? {
        key: sortedExpenseCats[0].key,
        label: sortedExpenseCats[0].label,
        dotColor: sortedExpenseCats[0].dotColor,
        totalCents: sortedExpenseCats[0].expenseCents,
      }
    : sortedAllCats[0]
      ? {
          key: sortedAllCats[0].key,
          label: sortedAllCats[0].label,
          dotColor: sortedAllCats[0].dotColor,
          totalCents: sortedAllCats[0].totalCents,
        }
      : null;

  const avgTxCents = entries.length > 0 ? Math.round(totalVolumeCents / entries.length) : 0;
  const dailyPaceBase = totalExpenseCents > 0 ? totalExpenseCents : totalVolumeCents;
  const dailyPaceCents = Math.round(dailyPaceBase / Math.max(1, spanDays));
  const settledPct =
    entries.length > 0 ? Math.round((settledEntryCount / entries.length) * 100) : 100;

  const settledInCents = Math.max(0, toCents(income));
  const settledOutCents = Math.max(0, toCents(expenses));
  const openInCents = Math.max(0, toCents(openIncome));
  const openOutCents = Math.max(0, toCents(openExpenses));
  const openTotalCents = openInCents + openOutCents;
  const grossFlowCents = settledInCents + settledOutCents + openTotalCents;
  const netSummary = netCash(income, expenses, currency);
  const netDiffCents = settledInCents - settledOutCents;
  const marginPct =
    settledInCents > 0
      ? Math.round((netDiffCents / settledInCents) * 100)
      : settledOutCents > 0
        ? -100
        : null;

  return {
    cashFlowBuckets: computedBuckets,
    insights: {
      topCategory: topExpenseCat,
      avgTxCents,
      dailyPaceCents,
      dailyPaceIsExpense: totalExpenseCents > 0,
      settledPct,
      openEntryCount,
      totalVolumeCents,
    },
    splitStats: {
      settledInCents,
      settledOutCents,
      openInCents,
      openOutCents,
      openTotalCents,
      grossFlowCents,
      settledIncomeCount,
      settledExpenseCount,
      openEntryCount,
      netSummary,
      netDiffCents,
      marginPct,
    },
  };
}

export function buildCategorySlices(params: {
  entries: Overview["entries"];
  catDirectionFilter: CategoryDirectionFilter;
  catGroupBy: CategoryGroupBy;
  activeTaxonomy: readonly CategoryMainItem[];
  resolvedEnd: string;
}): { activeSlices: CategorySlice[]; filteredTotalCents: number } {
  const { entries, catDirectionFilter, catGroupBy, activeTaxonomy, resolvedEnd } = params;

  const filtered = entries.filter((entry) => {
    if (catDirectionFilter === "expense") return entry.direction === "expense";
    if (catDirectionFilter === "income") return entry.direction === "income";
    return true;
  });

  const catMap = new Map<
    string,
    {
      key: string;
      label: string;
      parentLabel: string | null;
      mainId: string | null;
      dotColor: string;
      tone: CategoryTone;
      icon: CategoryIconKey;
      inflowCents: number;
      outflowCents: number;
      openCents: number;
      expenseCents: number;
      totalCents: number;
      count: number;
      subKeys: Set<string>;
    }
  >();

  for (const entry of filtered) {
    const amountCents = Math.max(0, entryBaseCents(entry));
    const isOpen =
      entry.status === "open" ||
      Boolean(entry.paid_on && resolvedEnd && entry.paid_on > resolvedEnd);
    const meta = getCategoryMeta(entry.category, entry.direction, activeTaxonomy);
    const mainCat = getMainCategoryFor(entry.category, entry.direction, activeTaxonomy);
    const rawSubKey = (entry.category ?? "").trim().toLowerCase() || meta.id;

    let sliceKey: string;
    let label: string;
    let parentLabel: string | null;
    let mainId: string | null;
    let tone: CategoryTone;
    let dotColor: string;
    let icon: CategoryIconKey;

    if (catGroupBy === "main") {
      if (mainCat) {
        sliceKey = mainCat.id;
        label = mainCat.label;
        parentLabel = null;
        mainId = mainCat.id;
        tone = mainCat.tone;
        dotColor = TONE_DOT_COLOR[mainCat.tone] ?? meta.dotColor;
        icon = mainCat.icon;
      } else {
        sliceKey = meta.mainId || meta.id;
        label = meta.mainLabel || meta.label;
        parentLabel = null;
        mainId = sliceKey;
        tone = meta.tone;
        dotColor = meta.dotColor;
        icon = meta.icon;
      }
    } else {
      sliceKey = rawSubKey;
      label = meta.label;
      const resolvedParent = mainCat?.label ?? (meta.isSubcategory ? meta.mainLabel : null);
      parentLabel =
        resolvedParent && resolvedParent.toLowerCase() !== label.toLowerCase()
          ? resolvedParent
          : null;
      mainId = mainCat?.id ?? meta.mainId ?? null;
      tone = meta.tone;
      dotColor = meta.dotColor;
      icon = meta.icon;
    }

    const existing = catMap.get(sliceKey) ?? {
      key: sliceKey,
      label,
      parentLabel,
      mainId,
      dotColor,
      tone,
      icon,
      inflowCents: 0,
      outflowCents: 0,
      openCents: 0,
      expenseCents: 0,
      totalCents: 0,
      count: 0,
      subKeys: new Set<string>(),
    };

    existing.totalCents += amountCents;
    if (entry.direction === "expense") existing.expenseCents += amountCents;
    if (isOpen) existing.openCents += amountCents;
    else if (entry.direction === "income") existing.inflowCents += amountCents;
    else existing.outflowCents += amountCents;
    existing.count += 1;
    existing.subKeys.add(rawSubKey);
    catMap.set(sliceKey, existing);
  }

  const sorted = Array.from(catMap.values()).sort(
    (a, b) => b.totalCents - a.totalCents || a.label.localeCompare(b.label),
  );
  const total = sorted.reduce((acc, item) => acc + item.totalCents, 0);

  const usedColors = new Set<string>();
  const pickDistinctMineralColor = (tone: CategoryTone, rankIdx: number): string => {
    const preferred = tone !== "cat-tone-slate" ? TONE_PREFERRED_DONUT_COLOR[tone] : undefined;
    if (preferred && !usedColors.has(preferred)) {
      usedColors.add(preferred);
      return preferred;
    }
    for (const candidate of MINERAL_DONUT_PALETTE) {
      if (!usedColors.has(candidate)) {
        usedColors.add(candidate);
        return candidate;
      }
    }
    return MINERAL_DONUT_PALETTE[rankIdx % MINERAL_DONUT_PALETTE.length];
  };

  const slices: CategorySlice[] = sorted.map((item, rankIdx) => {
    const memberKeys = Array.from(item.subKeys);
    const distinctColor = pickDistinctMineralColor(item.tone, rankIdx);
    return {
      key: item.key,
      label: item.label,
      parentLabel: item.parentLabel,
      mainId: item.mainId,
      dotColor: distinctColor,
      tone: item.tone,
      icon: item.icon,
      inflowCents: item.inflowCents,
      outflowCents: item.outflowCents,
      openCents: item.openCents,
      expenseCents: item.expenseCents,
      totalCents: item.totalCents,
      count: item.count,
      subCount: memberKeys.length,
      sharePct: total > 0 ? Math.max(1, Math.round((item.totalCents / total) * 100)) : 0,
      memberKeys,
    };
  });

  return { activeSlices: slices, filteredTotalCents: total };
}

export function buildCashFlowPlot(
  cashFlowBuckets: readonly CashFlowBucket[],
): CashFlowPlot | null {
  if (cashFlowBuckets.length === 0) return null;

  let rawMax = 0;
  let rawMin = 0;
  for (const b of cashFlowBuckets) {
    rawMax = Math.max(rawMax, b.inflowCents, b.outflowCents, b.openCents, b.cumulativeNetCents);
    rawMin = Math.min(rawMin, b.cumulativeNetCents);
  }

  if (rawMax === 0 && rawMin === 0) {
    rawMax = 10000;
  }

  const totalRange = rawMax - rawMin;
  const step = Math.max(1, niceStep(totalRange, 4));
  const yMax = Math.max(step, Math.ceil(rawMax / step) * step);
  const yMin = rawMin < 0 ? Math.floor(rawMin / step) * step : 0;
  const span = Math.max(1, yMax - yMin);

  const tickSet = new Set<number>();
  for (let v = yMin; v <= yMax + 0.5; v += step) {
    tickSet.add(Math.round(v));
    if (tickSet.size > 8) break;
  }
  if (yMin <= 0 && yMax >= 0) {
    tickSet.add(0);
  }
  const ticks = Array.from(tickSet).sort((a, b) => a - b);
  const showDecimals = step < 100;

  const toY = (cents: number) => PAD_TOP + ((yMax - cents) / span) * PLOT_H;
  const yZero = toY(0);

  const n = cashFlowBuckets.length;
  const slotW = PLOT_W / Math.max(1, n);
  const groupMaxW = Math.min(48, slotW * 0.66);

  const points: PlotPoint[] = cashFlowBuckets.map((b, idx) => ({
    x: PAD_LEFT + slotW * (idx + 0.5),
    y: toY(b.cumulativeNetCents),
  }));

  const linePath = buildSmoothSplinePath(points);
  const areaPath =
    points.length >= 2
      ? `${linePath} L ${points[points.length - 1].x.toFixed(1)} ${yZero.toFixed(1)} L ${points[0].x.toFixed(1)} ${yZero.toFixed(1)} Z`
      : "";

  const labelStep = n > 8 ? Math.ceil(n / 7) : 1;

  let dominantIdx = 0;
  let maxBucketTotal = -1;
  cashFlowBuckets.forEach((b, idx) => {
    const vol = b.inflowCents + b.outflowCents + b.openCents;
    if (vol > maxBucketTotal) {
      maxBucketTotal = vol;
      dominantIdx = idx;
    }
  });

  const rulerTicks = Array.from({ length: 45 }, (_, idx) => {
    const ratio = idx / 44;
    const x = PAD_LEFT + ratio * PLOT_W;
    const isMajor = idx % 4 === 0;
    const wave = 0.24 + 0.18 * Math.abs(Math.sin(idx * 0.45));
    const heightRatio = isMajor ? Math.min(0.86, wave + 0.34) : wave;
    return {
      x,
      y1: PAD_TOP + PLOT_H * (1 - heightRatio),
      y2: PAD_TOP + PLOT_H,
      isMajor,
    };
  });

  return {
    ticks,
    showDecimals,
    yMin,
    yMax,
    yZero,
    slotW,
    groupMaxW,
    points,
    linePath,
    areaPath,
    labelStep,
    dominantIdx,
    rulerTicks,
    toY,
  };
}

export function buildRingSlices(
  activeSlices: readonly CategorySlice[],
  filteredTotalCents: number,
): CategorySlice[] {
  if (activeSlices.length <= DONUT_MAX_NAMED_SLICES) {
    return [...activeSlices];
  }
  const head = activeSlices.slice(0, DONUT_MAX_NAMED_SLICES);
  const tail = activeSlices.slice(DONUT_MAX_NAMED_SLICES);
  const otherTotalCents = tail.reduce((acc, s) => acc + s.totalCents, 0);
  const otherInflowCents = tail.reduce((acc, s) => acc + s.inflowCents, 0);
  const otherOutflowCents = tail.reduce((acc, s) => acc + s.outflowCents, 0);
  const otherOpenCents = tail.reduce((acc, s) => acc + s.openCents, 0);
  const otherExpenseCents = tail.reduce((acc, s) => acc + s.expenseCents, 0);
  const otherCount = tail.reduce((acc, s) => acc + s.count, 0);
  const otherMemberKeys = Array.from(
    new Set(tail.flatMap((s) => [s.key, ...s.memberKeys])),
  );

  const otherSlice: CategorySlice = {
    key: OTHER_SLICE_KEY,
    label: "Other",
    parentLabel: null,
    mainId: null,
    dotColor: "var(--donut-other, #7d776c)",
    tone: "cat-tone-slate",
    icon: "default",
    inflowCents: otherInflowCents,
    outflowCents: otherOutflowCents,
    openCents: otherOpenCents,
    expenseCents: otherExpenseCents,
    totalCents: otherTotalCents,
    count: otherCount,
    subCount: tail.length,
    sharePct:
      filteredTotalCents > 0
        ? Math.max(1, Math.round((otherTotalCents / filteredTotalCents) * 100))
        : 0,
    memberKeys: otherMemberKeys,
    isOtherAggregate: true,
    otherCategoryCount: tail.length,
  };

  return [...head, otherSlice];
}

export function buildDonutArcs(ringSlices: readonly CategorySlice[]): DonutArc[] {
  const total = ringSlices.reduce((acc, item) => acc + item.totalCents, 0);
  if (total <= 0) return [];

  if (ringSlices.length === 1) {
    return [
      {
        slice: ringSlices[0],
        dashArray: `${DONUT_CIRCUMFERENCE.toFixed(2)} 0`,
        dashOffset: "0",
        isFullCircle: true,
      },
    ];
  }

  const capAllowance = DONUT_STROKE_BASE + 4;
  let offset = 0;

  return ringSlices.map((slice) => {
    const rawLength = (slice.totalCents / total) * DONUT_CIRCUMFERENCE;
    const visibleLength = Math.max(1.5, rawLength - capAllowance);
    const centeredOffset = offset + Math.max(0, (rawLength - visibleLength) / 2);
    const arc: DonutArc = {
      slice,
      dashArray: `${visibleLength.toFixed(2)} ${(DONUT_CIRCUMFERENCE - visibleLength).toFixed(2)}`,
      dashOffset: (-centeredOffset).toFixed(2),
      isFullCircle: false,
    };
    offset += rawLength;
    return arc;
  });
}

export function computeSplitPercentages(splitStats: SplitStats): SplitPercentages {
  const total = splitStats.grossFlowCents;
  if (total <= 0) {
    return { inflow: 0, outflow: 0, open: 0 };
  }
  return {
    inflow: Math.round((splitStats.settledInCents / total) * 100),
    outflow: Math.round((splitStats.settledOutCents / total) * 100),
    open: Math.round((splitStats.openTotalCents / total) * 100),
  };
}

export function computeMarginGaugeInflowPct(splitStats: SplitStats): number {
  const combined = splitStats.settledInCents + splitStats.settledOutCents;
  if (combined <= 0) return 50;
  return Math.round((splitStats.settledInCents / combined) * 100);
}

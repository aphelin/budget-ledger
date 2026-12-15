import type {
  CategoryIconKey,
  CategoryMainItem,
  CategoryTone,
} from "@/lib/categories";
import type { Overview, netCash } from "@/lib/ledger";

export type AnalyticsChartProps = {
  overview: Overview;
  startDate: string;
  endDate: string;
  periodLabel: string;
  selectedCategory: string | null;
  onSelectCategory: (key: string | null) => void;
  taxonomy?: readonly CategoryMainItem[];
  collapsed?: boolean;
  onToggleCollapse?: () => void;
};

export type AnalyticsMode = "cashflow" | "categories" | "split";
export type CashFlowSeriesKey = "inflow" | "outflow" | "open" | "net";
export type SplitSegmentKey = "inflow" | "outflow" | "open";
export type CategoryDirectionFilter = "expense" | "income" | "all";
export type CategoryGroupBy = "sub" | "main";

export type CashFlowBucket = {
  key: string;
  axisLabel: string;
  fullLabel: string;
  inflowCents: number;
  outflowCents: number;
  openCents: number;
  netCents: number;
  cumulativeNetCents: number;
  count: number;
};

export type CategorySlice = {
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
  subCount: number;
  sharePct: number;
  memberKeys: string[];
  isOtherAggregate?: boolean;
  otherCategoryCount?: number;
};

export type PlotPoint = { x: number; y: number };

export type RulerTick = {
  x: number;
  y1: number;
  y2: number;
  isMajor: boolean;
};

export type CashFlowPlot = {
  ticks: number[];
  showDecimals: boolean;
  yMin: number;
  yMax: number;
  yZero: number;
  slotW: number;
  groupMaxW: number;
  points: PlotPoint[];
  linePath: string;
  areaPath: string;
  labelStep: number;
  dominantIdx: number;
  rulerTicks: RulerTick[];
  toY: (cents: number) => number;
};

export type DonutArc = {
  slice: CategorySlice;
  dashArray: string;
  dashOffset: string;
  isFullCircle: boolean;
};

export type TopCategoryInsight = {
  key: string;
  label: string;
  dotColor: string;
  totalCents: number;
};

export type AnalyticsInsights = {
  topCategory: TopCategoryInsight | null;
  avgTxCents: number;
  dailyPaceCents: number;
  dailyPaceIsExpense: boolean;
  settledPct: number;
  openEntryCount: number;
  totalVolumeCents: number;
};

export type SplitStats = {
  settledInCents: number;
  settledOutCents: number;
  openInCents: number;
  openOutCents: number;
  openTotalCents: number;
  grossFlowCents: number;
  settledIncomeCount: number;
  settledExpenseCount: number;
  openEntryCount: number;
  netSummary: ReturnType<typeof netCash>;
  netDiffCents: number;
  marginPct: number | null;
};

export type SplitPercentages = {
  inflow: number;
  outflow: number;
  open: number;
};

export type DirectionCounts = {
  expense: number;
  income: number;
  all: number;
};

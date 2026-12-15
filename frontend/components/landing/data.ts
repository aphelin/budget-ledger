export type TimeframeKey = "day" | "week" | "month" | "year";

export type SampleReceipt = {
  id: string;
  counterparty: string;
  filename: string;
  shortFile: string;
  reference: string;
  category: string;
  issuedOn: string;
  status: "Verified" | "Open";
  amount: number;
  currency: string;
  note: string;
  sharePct: number;
};

export type ConvertedSampleReceipt = SampleReceipt & {
  converted: number;
};

export type ChartPoint = {
  label: string;
  value: number;
  x: number;
  y: number;
};

export type SwitchboardState = "pending" | "editing" | "saved" | "rejected";

export type LandingArtworks = {
  currencyGlobeDark: string;
  currencyGlobeLight: string;
  receiptAuditDark: string;
  receiptAuditLight: string;
};

export type ReferenceCorridorItem = {
  readonly code: string;
  readonly name: string;
  readonly sampleId: string | null;
  readonly unitRate: number;
};

export const SAMPLE_RECEIPTS: readonly SampleReceipt[] = [
  {
    id: "berlin-cloud",
    counterparty: "Berlin Cloud GmbH",
    filename: "berlin-cloud-invoice.pdf",
    shortFile: "berlin-cloud.pdf",
    reference: "BC-0418",
    category: "Cloud & Infrastructure",
    issuedOn: "Sample · Day 12",
    status: "Verified",
    amount: 420.0,
    currency: "EUR",
    note: "Managed Postgres cluster and EU compute nodes",
    sharePct: 42,
  },
  {
    id: "london-rail",
    counterparty: "London Rail Express",
    filename: "london-rail-pass.png",
    shortFile: "london-rail.png",
    reference: "LRE-88912",
    category: "Travel & Transit",
    issuedOn: "Sample · Day 19",
    status: "Verified",
    amount: 185.0,
    currency: "GBP",
    note: "Client workshop return ticket (London to Edinburgh)",
    sharePct: 31,
  },
  {
    id: "tbilisi-studio",
    counterparty: "Tbilisi Print Studio",
    filename: "tbilisi-studio-inv.docx",
    shortFile: "tbilisi-studio.docx",
    reference: "TPS-0109",
    category: "Design & Print",
    issuedOn: "Sample · Day 24",
    status: "Open",
    amount: 310.0,
    currency: "GEL",
    note: "Quarterly client deck printing and linen binding",
    sharePct: 16,
  },
];

export const TIMEFRAME_DATA: Record<
  TimeframeKey,
  {
    label: string;
    balance: number;
    delta: string;
    volume: number;
    points: readonly ChartPoint[];
    defaultIndex: number;
  }
> = {
  day: {
    label: "Day",
    balance: 12847.42,
    delta: "+$412.80 today",
    volume: 1840,
    defaultIndex: 4,
    points: [
      { label: "09:00", value: 1120, x: 24, y: 126 },
      { label: "11:00", value: 1860, x: 112, y: 102 },
      { label: "13:00", value: 1640, x: 200, y: 110 },
      { label: "15:00", value: 2940, x: 288, y: 74 },
      { label: "17:00", value: 4820, x: 376, y: 38 },
      { label: "19:00", value: 4380, x: 464, y: 52 },
      { label: "21:00", value: 5120, x: 552, y: 32 },
    ],
  },
  week: {
    label: "Week",
    balance: 14192.15,
    delta: "+$1,640.20 this week",
    volume: 6480,
    defaultIndex: 4,
    points: [
      { label: "Mon", value: 2140, x: 24, y: 118 },
      { label: "Tue", value: 3080, x: 112, y: 92 },
      { label: "Wed", value: 2620, x: 200, y: 104 },
      { label: "Thu", value: 3890, x: 288, y: 66 },
      { label: "Fri", value: 4820, x: 376, y: 40 },
      { label: "Sat", value: 4510, x: 464, y: 50 },
      { label: "Sun", value: 5340, x: 552, y: 28 },
    ],
  },
  month: {
    label: "Month",
    balance: 12847.42,
    delta: "Sample month net",
    volume: 18420,
    defaultIndex: 4,
    points: [
      { label: "Day 02", value: 1840, x: 24, y: 124 },
      { label: "Day 07", value: 2920, x: 112, y: 96 },
      { label: "Day 12", value: 2480, x: 200, y: 108 },
      { label: "Day 16", value: 3640, x: 288, y: 72 },
      { label: "Day 21", value: 4820, x: 376, y: 36 },
      { label: "Day 25", value: 4190, x: 464, y: 56 },
      { label: "Day 29", value: 5290, x: 552, y: 28 },
    ],
  },
  year: {
    label: "Year",
    balance: 94610.8,
    delta: "12-month sample",
    volume: 148200,
    defaultIndex: 4,
    points: [
      { label: "Q1", value: 2410, x: 24, y: 120 },
      { label: "Apr", value: 3180, x: 112, y: 98 },
      { label: "Jun", value: 3560, x: 200, y: 86 },
      { label: "Aug", value: 4120, x: 288, y: 68 },
      { label: "Oct", value: 4820, x: 376, y: 40 },
      { label: "Nov", value: 5180, x: 464, y: 34 },
      { label: "Dec", value: 5640, x: 552, y: 24 },
    ],
  },
};

export const SPLINE_EQUALIZER_TICKS: readonly { x: number; top: number }[] = Array.from(
  { length: 34 },
  (_, i) => {
    const x = 24 + i * 16;
    const wave =
      Math.sin(i * 0.62) * 20 +
      Math.cos(i * 0.29) * 16 +
      Math.sin(i * 1.15) * 9;
    const top = Math.max(26, Math.min(118, Math.round(74 + wave)));
    return { x, top };
  },
);

export const PIPELINE_STEPS = [
  {
    name: "Upload",
    tag: "5 file types",
    desc: "Drop in PDFs, receipt photos, Word invoices, or plain text bills. Every file stays in your private account.",
  },
  {
    name: "Extract",
    tag: "Draft preview",
    desc: "Local Ollama or Cloud AI reads the vendor, invoice reference, currency, date, category, and total into an editable draft.",
  },
  {
    name: "Convert",
    tag: "34 currencies",
    desc: "Each entry stores the original amount and currency with 34-currency Reference FX conversion on every query.",
  },
  {
    name: "Confirm",
    tag: "SQL + citations",
    desc: "Approved rows update your monthly budgets right away and stay linked to the source file when you ask questions.",
  },
] as const;

export const VERIFICATION_STAGES = [
  {
    id: "vault",
    label: "Saved to your private S3 storage",
    detail:
      "Records a SHA-256 checksum, ties the file to your account ID, and indexes document search chunks on upload.",
  },
  {
    id: "draft",
    label: "Parsed into an editable draft",
    detail: "You check the vendor, currency, date, and category before any ledger entry is posted.",
  },
  {
    id: "fx",
    label: "Converted with Reference FX",
    detail:
      "Stores the original amount and currency with 34-currency Reference FX conversion on every query.",
  },
  {
    id: "ledger",
    label: "Posted to your ledger on approval",
    detail:
      "Documents and search chunks are indexed on upload; ledger entries are posted to PostgreSQL only after you click Confirm & Save.",
  },
] as const;

export const REFERENCE_CORRIDORS = [
  { code: "EUR", name: "Euro", sampleId: "berlin-cloud" },
  { code: "GBP", name: "British pound", sampleId: "london-rail" },
  { code: "GEL", name: "Georgian lari", sampleId: "tbilisi-studio" },
  { code: "CHF", name: "Swiss franc", sampleId: null },
] as const;

export const SWITCHBOARD_SAMPLE = {
  vendor: "Nordic Hosting AB",
  filename: "nordic-hosting-invoice.pdf",
  reference: "INV-904",
  defaultAmountEur: "240.00",
  defaultCategory: "Cloud & Hosting",
  citationSource: "Source file: nordic-hosting-invoice.pdf, page 1",
  citationQuote:
    '"Dedicated EU cluster renewal, Subtotal €240.00, EU VAT 0% Reverse Charge, Net 14"',
} as const;

export const BASELINE_MONTHLY_INFLOW = 14850;
export const BASELINE_OTHER_EXPENSES = 6120.4;

export function buildSmoothPath(points: readonly ChartPoint[]): string {
  if (points.length === 0) return "";
  let d = `M ${points[0].x} ${points[0].y}`;
  for (let i = 0; i < points.length - 1; i += 1) {
    const p0 = points[i];
    const p1 = points[i + 1];
    const midX = (p0.x + p1.x) / 2;
    d += ` C ${midX} ${p0.y}, ${midX} ${p1.y}, ${p1.x} ${p1.y}`;
  }
  return d;
}

export function buildAreaPath(points: readonly ChartPoint[], baselineY: number): string {
  if (points.length === 0) return "";
  const line = buildSmoothPath(points);
  const last = points[points.length - 1];
  const first = points[0];
  return `${line} L ${last.x} ${baselineY} L ${first.x} ${baselineY} Z`;
}

export function splitFormattedCurrency(formatted: string): {
  whole: string;
  fraction: string;
} {
  const dotIdx = formatted.lastIndexOf(".");
  if (dotIdx <= 0) {
    return { whole: formatted, fraction: "" };
  }
  return {
    whole: formatted.slice(0, dotIdx),
    fraction: formatted.slice(dotIdx),
  };
}

import { isSupportedCurrency } from "@/components/fx-converter";
import { currencyMinorUnits } from "./money";
import type {
  CadenceUnit,
  Draft,
  FxRatesResponse,
  LedgerDocument,
  LedgerEntry,
  PeriodSelection,
  ProposedActionType,
  SubscriptionStatus,
} from "./types";

export const MONTH_RE = /^(\d{4})-(0[1-9]|1[0-2])$/;
export const ISO_DATE_RE = /^(\d{4})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/;

export function parseFxRates(
  resp: FxRatesResponse | null | undefined,
): Record<string, number> | undefined {
  if (!resp?.rates_to_usd) return undefined;
  const parsed: Record<string, number> = {};
  for (const [code, raw] of Object.entries(resp.rates_to_usd)) {
    const num = Number(raw);
    if (Number.isFinite(num) && num > 0) {
      parsed[code.toUpperCase()] = num;
    }
  }
  return Object.keys(parsed).length > 0 ? parsed : undefined;
}

export function formatCompactTokens(value: number): string {
  if (value >= 1_000_000) {
    const millions = value / 1_000_000;
    return (millions >= 10 ? millions.toFixed(0) : millions.toFixed(1).replace(/\.0$/, "")) + "M";
  }
  if (value >= 1_000) {
    const thousands = value / 1_000;
    return (thousands >= 100 ? thousands.toFixed(0) : thousands.toFixed(1).replace(/\.0$/, "")) + "k";
  }
  return String(Math.max(0, Math.round(value)));
}

// The API bills subscriptions and picks default periods by the ledger's date, which can differ
// from the browser's around midnight. Once GET /api/meta has reported it, "today" is that date,
// rolling over at midnight in the ledger's timezone; until then the browser's date stands in.
let ledgerClock: { calendar: Intl.DateTimeFormat; dayOffset: number } | null = null;

function calendarDate(calendar: Intl.DateTimeFormat, at: Date): string {
  const parts = calendar.formatToParts(at);
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((item) => item.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}

function zoneCalendar(timeZone: string): Intl.DateTimeFormat {
  const options = { year: "numeric", month: "2-digit", day: "2-digit" } as const;
  try {
    return new Intl.DateTimeFormat("en-US", { ...options, timeZone });
  } catch {
    return new Intl.DateTimeFormat("en-US", options);
  }
}

/**
 * Adopts the ledger's date from GET /api/meta. `requestedAt` is when that request was sent: the
 * server read its clock between then and now, so a date that matches either moment is in step
 * with the browser, and a ledger midnight that fell in between is not mistaken for skew.
 */
export function syncLedgerClock(today: string, timeZone: string, requestedAt?: Date): void {
  if (!ISO_DATE_RE.test(today)) return;
  const calendar = zoneCalendar(timeZone);
  const shownDate = calendarDate(calendar, new Date());
  const sentDate = requestedAt ? calendarDate(calendar, requestedAt) : shownDate;
  // A skewed browser clock or an unknown timezone would otherwise disagree with the server.
  const dayOffset =
    today === shownDate || today === sentDate
      ? 0
      : Math.round(
          (Date.parse(today + "T00:00:00Z") - Date.parse(shownDate + "T00:00:00Z")) / 86_400_000,
        );
  ledgerClock = { calendar, dayOffset };
}

/** Today's date (YYYY-MM-DD) in the ledger's calendar; see syncLedgerClock. */
export function todayIso(): string {
  if (!ledgerClock) {
    const date = new Date();
    return (
      date.getFullYear() +
      "-" +
      String(date.getMonth() + 1).padStart(2, "0") +
      "-" +
      String(date.getDate()).padStart(2, "0")
    );
  }
  const date = calendarDate(ledgerClock.calendar, new Date());
  return ledgerClock.dayOffset ? shiftIsoDate(date, ledgerClock.dayOffset) : date;
}

/** The current month (YYYY-MM) in the ledger's calendar. */
export function localMonth(): string {
  return todayIso().slice(0, 7);
}

export function shiftMonth(month: string, delta: number): string {
  const match = MONTH_RE.exec(month);
  if (!match) return localMonth();
  const year = Number(match[1]);
  const index = Number(match[2]) - 1 + delta;
  const shifted = new Date(Date.UTC(year, index, 1));
  return shifted.getUTCFullYear() + "-" + String(shifted.getUTCMonth() + 1).padStart(2, "0");
}

export function shiftIsoDate(iso: string, deltaDays: number): string {
  const match = ISO_DATE_RE.exec(iso);
  if (!match) return todayIso();
  const date = new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]) + deltaDays));
  return (
    date.getUTCFullYear() +
    "-" +
    String(date.getUTCMonth() + 1).padStart(2, "0") +
    "-" +
    String(date.getUTCDate()).padStart(2, "0")
  );
}

export function monthBounds(month: string): { startDate: string; endDate: string } {
  const match = MONTH_RE.exec(month);
  const safeMonth = match ? month : localMonth();
  const year = Number(safeMonth.slice(0, 4));
  const monthNum = Number(safeMonth.slice(5, 7));
  const lastDay = new Date(Date.UTC(year, monthNum, 0)).getUTCDate();
  return {
    startDate: `${safeMonth}-01`,
    endDate: `${safeMonth}-${String(lastDay).padStart(2, "0")}`,
  };
}

export function monthLabel(month: string): string {
  if (!MONTH_RE.test(month)) return month;
  const date = new Date(month + "-01T12:00:00Z");
  return new Intl.DateTimeFormat("en", { month: "long", year: "numeric", timeZone: "UTC" }).format(date);
}

function shortMonthName(month: string): string {
  const date = new Date(month + "-01T12:00:00Z");
  return new Intl.DateTimeFormat("en", { month: "short", timeZone: "UTC" }).format(date);
}

function shortMonthYear(month: string): string {
  const date = new Date(month + "-01T12:00:00Z");
  return new Intl.DateTimeFormat("en", { month: "short", year: "numeric", timeZone: "UTC" }).format(date);
}

export function shortDate(iso: string | null): string {
  if (!iso) return "—";
  if (!ISO_DATE_RE.test(iso)) return iso;
  const date = new Date(iso + "T12:00:00Z");
  return new Intl.DateTimeFormat("en", { month: "short", day: "2-digit", timeZone: "UTC" }).format(date);
}

export function periodBounds(period: PeriodSelection): {
  month: string;
  startDate: string;
  endDate: string;
  label: string;
  isRange: boolean;
} {
  if (period.mode === "month") {
    const safeMonth = MONTH_RE.test(period.month) ? period.month : localMonth();
    const { startDate, endDate } = monthBounds(safeMonth);
    return {
      month: safeMonth,
      startDate,
      endDate,
      label: monthLabel(safeMonth),
      isRange: false,
    };
  }

  if (period.mode === "months") {
    const rawStart = MONTH_RE.test(period.startMonth) ? period.startMonth : localMonth();
    const rawEnd = MONTH_RE.test(period.endMonth) ? period.endMonth : rawStart;
    const [startMonth, endMonth] = rawStart <= rawEnd ? [rawStart, rawEnd] : [rawEnd, rawStart];

    if (startMonth === endMonth) {
      const { startDate, endDate } = monthBounds(startMonth);
      return {
        month: startMonth,
        startDate,
        endDate,
        label: monthLabel(startMonth),
        isRange: false,
      };
    }

    const { startDate } = monthBounds(startMonth);
    const { endDate } = monthBounds(endMonth);
    const sameYear = startMonth.slice(0, 4) === endMonth.slice(0, 4);
    const label = sameYear
      ? `${shortMonthName(startMonth)} – ${shortMonthYear(endMonth)}`
      : `${shortMonthYear(startMonth)} – ${shortMonthYear(endMonth)}`;

    return {
      month: endMonth,
      startDate,
      endDate,
      label,
      isRange: true,
    };
  }

  const rawStart = ISO_DATE_RE.test(period.startDate) ? period.startDate : todayIso();
  const rawEnd = ISO_DATE_RE.test(period.endDate) ? period.endDate : rawStart;
  const [startDate, endDate] = rawStart <= rawEnd ? [rawStart, rawEnd] : [rawEnd, rawStart];
  const month = endDate.slice(0, 7);

  let label: string;
  if (startDate === endDate) {
    label = `${shortDate(startDate)}, ${startDate.slice(0, 4)}`;
  } else if (startDate.slice(0, 4) === endDate.slice(0, 4)) {
    label = `${shortDate(startDate)} – ${shortDate(endDate)}, ${endDate.slice(0, 4)}`;
  } else {
    label = `${shortDate(startDate)}, ${startDate.slice(0, 4)} – ${shortDate(endDate)}, ${endDate.slice(0, 4)}`;
  }

  return {
    month,
    startDate,
    endDate,
    label,
    isRange: true,
  };
}

export function shiftPeriod(period: PeriodSelection, delta: number): PeriodSelection {
  if (period.mode === "month") {
    return { mode: "month", month: shiftMonth(period.month, delta) };
  }

  if (period.mode === "months") {
    const rawStart = MONTH_RE.test(period.startMonth) ? period.startMonth : localMonth();
    const rawEnd = MONTH_RE.test(period.endMonth) ? period.endMonth : rawStart;
    const [startMonth, endMonth] = rawStart <= rawEnd ? [rawStart, rawEnd] : [rawEnd, rawStart];
    const startYear = Number(startMonth.slice(0, 4));
    const startIdx = Number(startMonth.slice(5, 7));
    const endYear = Number(endMonth.slice(0, 4));
    const endIdx = Number(endMonth.slice(5, 7));
    const spanMonths = Math.max(1, (endYear - startYear) * 12 + (endIdx - startIdx) + 1);
    return {
      mode: "months",
      startMonth: shiftMonth(startMonth, delta * spanMonths),
      endMonth: shiftMonth(endMonth, delta * spanMonths),
    };
  }

  const rawStart = ISO_DATE_RE.test(period.startDate) ? period.startDate : todayIso();
  const rawEnd = ISO_DATE_RE.test(period.endDate) ? period.endDate : rawStart;
  const [startDate, endDate] = rawStart <= rawEnd ? [rawStart, rawEnd] : [rawEnd, rawStart];
  const startMs = Date.parse(startDate + "T12:00:00Z");
  const endMs = Date.parse(endDate + "T12:00:00Z");
  const spanDays = Math.max(1, Math.round((endMs - startMs) / 86_400_000) + 1);
  return {
    mode: "days",
    startDate: shiftIsoDate(startDate, delta * spanDays),
    endDate: shiftIsoDate(endDate, delta * spanDays),
  };
}

const CSV_PURE_NUMBER_RE = /^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$/;
const CSV_FORMULA_PREFIX_RE = /^[=+\-@\t\r]/;

function escapeCsvCell(value: string | null | undefined): string {
  const raw = value ?? "";
  const trimmed = raw.trim();
  const isPureNumber = CSV_PURE_NUMBER_RE.test(raw);
  const safe =
    !isPureNumber &&
    (CSV_FORMULA_PREFIX_RE.test(raw) || CSV_FORMULA_PREFIX_RE.test(trimmed))
      ? "'" + raw
      : raw;
  if (/[",\r\n]/.test(safe)) {
    return '"' + safe.replaceAll('"', '""') + '"';
  }
  return safe;
}

export function exportEntriesCsv(entries: LedgerEntry[], label: string): void {
  if (typeof window === "undefined" || typeof document === "undefined") return;

  const headers = [
    "Date",
    "Status",
    "Direction",
    "Counterparty",
    "Category",
    "Description",
    "Reference",
    "Amount",
    "Currency",
    "Base amount",
    "Base currency",
    "FX rate",
    "Issued date",
    "Paid date",
    "Entry ID",
    "Document ID",
  ];

  const rows = entries.map((entry) => {
    const baseAmount = entry.base_amount ?? entry.amount ?? "";
    const baseCurrency = entry.base_currency ?? entry.currency ?? "";
    const sameCurrency =
      Boolean(entry.currency) &&
      Boolean(baseCurrency) &&
      entry.currency!.trim().toUpperCase() === baseCurrency.trim().toUpperCase();
    const fxRate = entry.fx_rate ?? (sameCurrency ? "1.000000" : "");

    return [
      entry.paid_on ?? entry.issued_on ?? "",
      entry.status ?? "",
      entry.direction ?? "",
      entry.counterparty ?? "",
      entry.category ?? "",
      entry.description ?? "",
      entry.reference ?? "",
      entry.amount ?? "",
      entry.currency ?? "",
      baseAmount,
      baseCurrency,
      fxRate,
      entry.issued_on ?? "",
      entry.paid_on ?? "",
      entry.id,
      entry.document_id,
    ];
  });

  const lines = [headers, ...rows].map((row) => row.map(escapeCsvCell).join(","));
  const csv = lines.join("\r\n") + "\r\n";

  const slug =
    label
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-+|-+$/g, "") || "entries";

  const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `budget-ledger-${slug}.csv`;
  link.style.display = "none";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function money(amount: string | null, currency: string | null): string {
  if (amount === null) return "—";
  const trimmed = amount.trim();
  if (!trimmed) return "—";
  const code = currency?.trim().toUpperCase() ?? "";
  if (!code) return trimmed;
  if (!/^[A-Z]{3}$/.test(code) || !Number.isFinite(Number(trimmed))) {
    return trimmed + " " + code;
  }

  const digits = currencyMinorUnits(code);
  try {
    return new Intl.NumberFormat("en", {
      style: "currency",
      currency: code,
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    }).format(trimmed as `${number}`);
  } catch {
    return trimmed + " " + code;
  }
}

export function toCents(amount: string | null | undefined): number {
  if (!amount) return 0;
  const trimmed = amount.trim();
  if (!/^-?\d+(?:\.\d{1,2})?$/.test(trimmed)) return 0;
  const negative = trimmed.startsWith("-");
  const unsigned = negative ? trimmed.slice(1) : trimmed;
  const [whole, frac = ""] = unsigned.split(".");
  const cents = Number(whole) * 100 + Number(frac.padEnd(2, "0"));
  return negative ? -cents : cents;
}

export function entryBaseCents(entry: LedgerEntry): number {
  return toCents(entry.base_amount ?? entry.amount);
}

export function formatCents(cents: number, currency: string): string {
  return money((cents / 100).toFixed(2), currency);
}

export function netCash(
  income: string,
  expenses: string,
  currency: string,
): { formatted: string; absFormatted: string; sign: "positive" | "negative" | "zero" } {
  const diff = toCents(income) - toCents(expenses);
  const absFormatted = formatCents(Math.abs(diff), currency);
  if (diff > 0) return { formatted: "+" + absFormatted, absFormatted, sign: "positive" };
  if (diff < 0) return { formatted: "−" + absFormatted, absFormatted, sign: "negative" };
  return { formatted: absFormatted, absFormatted, sign: "zero" };
}

export function totalUnpaid(
  openIncome: string,
  openExpenses: string,
  currency: string,
): { formatted: string; cents: number; openIncomeCents: number; openExpensesCents: number } {
  const openIncomeCents = Math.max(0, toCents(openIncome));
  const openExpensesCents = Math.max(0, toCents(openExpenses));
  const cents = openIncomeCents + openExpensesCents;
  return {
    formatted: formatCents(cents, currency),
    cents,
    openIncomeCents,
    openExpensesCents,
  };
}

export function normalizeAmountInput(raw: string): string | null {
  const stripped = raw.replace(/[^\d,.\-+\s]/g, "").replace(/\s+/g, "");
  if (!stripped) return null;
  let normalized = stripped;
  if (normalized.includes(",") && normalized.includes(".")) {
    if (normalized.lastIndexOf(",") > normalized.lastIndexOf(".")) {
      normalized = normalized.replaceAll(".", "").replace(",", ".");
    } else {
      normalized = normalized.replaceAll(",", "");
    }
  } else if (/^[+-]?\d+,\d{1,2}$/.test(normalized)) {
    normalized = normalized.replace(",", ".");
  } else if (normalized.includes(",")) {
    normalized = normalized.replaceAll(",", "");
  }
  return normalized;
}

export function fileKindBadge(filename: string): string {
  const ext = filename.split(".").pop()?.toLowerCase() ?? "";
  if (ext === "pdf") return "PDF";
  if (ext === "docx") return "DOCX";
  if (ext === "txt") return "TXT";
  if (ext === "png" || ext === "jpg" || ext === "jpeg") return "IMG";
  return "FILE";
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
  return (bytes / (1024 * 1024)).toFixed(2) + " MB";
}

export function titleCase(text: string): string {
  return text
    .trim()
    .split(/[\s_-]+/)
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(" ");
}

export function buildApprovableDraft(
  doc: LedgerDocument,
  fallbackCurrency: string,
  inferredCategory?: string | null,
  fxRates?: Record<string, number>,
): Draft | null {
  const draft = doc.draft;
  if (!draft) return null;
  if (draft.direction !== "income" && draft.direction !== "expense") return null;
  if (draft.status !== "paid" && draft.status !== "open") return null;

  const normalizedAmount = draft.amount ? normalizeAmountInput(draft.amount) : null;
  if (!normalizedAmount || !Number.isFinite(Number(normalizedAmount)) || Number(normalizedAmount) <= 0) {
    return null;
  }

  const currency = (draft.currency?.trim() || fallbackCurrency || "USD").toUpperCase();
  if (!isSupportedCurrency(currency, fxRates)) return null;

  const issuedOn = draft.issued_on?.trim() || draft.paid_on?.trim() || null;
  if (!issuedOn || !ISO_DATE_RE.test(issuedOn)) return null;

  const paidOn =
    draft.status === "paid" ? draft.paid_on?.trim() || issuedOn : null;
  if (draft.status === "paid" && (!paidOn || !ISO_DATE_RE.test(paidOn))) return null;

  const counterparty = draft.counterparty?.trim() || draft.description?.trim() || null;
  if (!counterparty) return null;

  const description = draft.description?.trim() || counterparty;
  const category =
    draft.category?.trim() ||
    inferredCategory?.trim() ||
    (draft.direction === "income" ? "revenue" : "services");

  return {
    direction: draft.direction,
    status: draft.status,
    counterparty,
    reference: draft.reference?.trim() || null,
    description,
    category,
    amount: normalizedAmount,
    currency,
    issued_on: issuedOn,
    paid_on: paidOn,
    evidence: draft.evidence ?? null,
    ...(draft.is_recurring
      ? {
          is_recurring: true,
          cadence_unit: draft.cadence_unit ?? "month",
          cadence_interval: draft.cadence_interval ?? 1,
          billing_day: draft.billing_day ?? null,
          billing_month: draft.billing_month ?? null,
        }
      : {}),
  };
}

export function isSubscriptionActionType(type: ProposedActionType): boolean {
  return (
    type === "create_subscription" ||
    type === "update_subscription" ||
    type === "cancel_subscription" ||
    type === "pause_subscription" ||
    type === "resume_subscription" ||
    type === "delete_subscription"
  );
}

export const CALENDAR_MONTH_NAMES = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
] as const;

export const CALENDAR_MONTH_SHORT = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
] as const;

export function ordinalDay(day: number): string {
  const safe = Math.max(1, Math.min(31, Math.round(day)));
  const mod100 = safe % 100;
  if (mod100 >= 11 && mod100 <= 13) return `${safe}th`;
  const mod10 = safe % 10;
  if (mod10 === 1) return `${safe}st`;
  if (mod10 === 2) return `${safe}nd`;
  if (mod10 === 3) return `${safe}rd`;
  return `${safe}th`;
}

export function formatCadenceLabelClient(
  unit: CadenceUnit,
  interval = 1,
  billingDay?: number | null,
  billingMonth?: number | null,
): string {
  const n = Math.max(1, Math.round(interval || 1));
  if (unit === "day") {
    return n === 1 ? "Daily" : `Every ${n} days`;
  }
  if (unit === "week") {
    return n === 1 ? "Weekly" : `Every ${n} weeks`;
  }
  if (unit === "month") {
    if (n === 1) {
      return billingDay ? `Monthly · Day ${billingDay}` : "Monthly";
    }
    return `Every ${n} months`;
  }
  const monthShort =
    billingMonth && billingMonth >= 1 && billingMonth <= 12
      ? CALENDAR_MONTH_SHORT[billingMonth - 1]
      : null;
  if (n === 1) {
    if (monthShort && billingDay) return `Yearly · ${monthShort} ${billingDay}`;
    if (monthShort) return `Yearly · ${monthShort}`;
    return "Yearly";
  }
  return `Every ${n} years`;
}

export function formatScheduleSummaryClient(
  unit: CadenceUnit,
  interval = 1,
  billingDay?: number | null,
  billingMonth?: number | null,
): string {
  const n = Math.max(1, Math.round(interval || 1));
  if (unit === "day") {
    return n === 1 ? "Charged every day" : `Charged every ${n} days`;
  }
  if (unit === "week") {
    return n === 1 ? "Charged every week" : `Charged every ${n} weeks`;
  }
  if (unit === "month") {
    const daySuffix = billingDay ? ` on the ${ordinalDay(billingDay)}` : "";
    return n === 1
      ? `Charged monthly${daySuffix}`
      : `Charged every ${n} months${daySuffix}`;
  }
  const monthName =
    billingMonth && billingMonth >= 1 && billingMonth <= 12
      ? CALENDAR_MONTH_NAMES[billingMonth - 1]
      : null;
  if (n === 1) {
    if (monthName && billingDay) {
      return `Charged every ${ordinalDay(billingDay)} of ${monthName}`;
    }
    if (monthName) return `Charged yearly in ${monthName}`;
    return "Charged once a year";
  }
  if (monthName && billingDay) {
    return `Charged every ${n} years on ${monthName} ${billingDay}`;
  }
  return `Charged every ${n} years`;
}

export function formatRateSuffix(unit?: CadenceUnit | null, interval?: number | null): string {
  if (!unit) return "/mo";
  const n = Math.max(1, Math.round(interval || 1));
  if (unit === "day") return n === 1 ? "/day" : `/${n} days`;
  if (unit === "week") return n === 1 ? "/wk" : `/${n} wk`;
  if (unit === "month") return n === 1 ? "/mo" : `/${n} mo`;
  return n === 1 ? "/yr" : `/${n} yr`;
}

export function computeMonthlyEquivalentNumber(
  amount: number,
  unit: CadenceUnit,
  interval = 1,
): number {
  if (!Number.isFinite(amount) || amount <= 0) return 0;
  const n = Math.max(1, Math.round(interval || 1));
  if (unit === "day") return (amount * 30.4375) / n;
  if (unit === "week") return (amount * 52) / (12 * n);
  if (unit === "month") return amount / n;
  return amount / (12 * n);
}

export function computeAnnualEquivalentNumber(
  amount: number,
  unit: CadenceUnit,
  interval = 1,
): number {
  if (!Number.isFinite(amount) || amount <= 0) return 0;
  const n = Math.max(1, Math.round(interval || 1));
  if (unit === "day") return (amount * 365.25) / n;
  if (unit === "week") return (amount * 52) / n;
  if (unit === "month") return (amount * 12) / n;
  return amount / n;
}

function daysInUtcMonth(year: number, month1Based: number): number {
  return new Date(Date.UTC(year, month1Based, 0)).getUTCDate();
}

function formatUtcIso(year: number, month1Based: number, day: number): string {
  return (
    String(year).padStart(4, "0") +
    "-" +
    String(month1Based).padStart(2, "0") +
    "-" +
    String(day).padStart(2, "0")
  );
}

export function computeFirstOccurrenceClient(
  startOnIso: string,
  unit: CadenceUnit,
  interval = 1,
  billingDay?: number | null,
  billingMonth?: number | null,
): string {
  const cleanStart = ISO_DATE_RE.test(startOnIso) ? startOnIso : todayIso();
  const startYear = Number(cleanStart.slice(0, 4));
  const startMonth = Number(cleanStart.slice(5, 7));
  const startDay = Number(cleanStart.slice(8, 10));
  const n = Math.max(1, Math.round(interval || 1));

  if (unit === "day" || unit === "week") {
    return cleanStart;
  }
  if (unit === "month") {
    const targetDay = billingDay && billingDay >= 1 && billingDay <= 31 ? billingDay : startDay;
    const clampedCur = Math.min(targetDay, daysInUtcMonth(startYear, startMonth));
    const candidate = formatUtcIso(startYear, startMonth, clampedCur);
    if (candidate >= cleanStart) return candidate;
    const nextMonthIdx = startMonth - 1 + n;
    const nextDate = new Date(Date.UTC(startYear, nextMonthIdx, 1));
    const ny = nextDate.getUTCFullYear();
    const nm = nextDate.getUTCMonth() + 1;
    const nd = Math.min(targetDay, daysInUtcMonth(ny, nm));
    return formatUtcIso(ny, nm, nd);
  }
  // year
  const targetMonth =
    billingMonth && billingMonth >= 1 && billingMonth <= 12 ? billingMonth : startMonth;
  const targetDay = billingDay && billingDay >= 1 && billingDay <= 31 ? billingDay : startDay;
  const clampedThisYear = Math.min(targetDay, daysInUtcMonth(startYear, targetMonth));
  const candidate = formatUtcIso(startYear, targetMonth, clampedThisYear);
  if (candidate >= cleanStart) return candidate;
  const nextYear = startYear + n;
  const clampedNext = Math.min(targetDay, daysInUtcMonth(nextYear, targetMonth));
  return formatUtcIso(nextYear, targetMonth, clampedNext);
}

export function formatLongIsoDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const clean = iso.trim();
  if (!ISO_DATE_RE.test(clean)) return clean;
  const date = new Date(clean + "T12:00:00Z");
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  }).format(date);
}

export function formatRenewalCountdown(
  nextChargeIso: string | null | undefined,
  status: SubscriptionStatus,
): { label: string; tone: "urgent" | "soon" | "calm" | "muted" } {
  if (status === "paused") return { label: "Paused", tone: "muted" };
  if (status === "cancelled") return { label: "Cancelled", tone: "muted" };
  if (!nextChargeIso || !ISO_DATE_RE.test(nextChargeIso)) {
    return { label: "Scheduled", tone: "calm" };
  }
  const todayStr = todayIso();
  const todayMs = Date.parse(todayStr + "T12:00:00Z");
  const nextMs = Date.parse(nextChargeIso + "T12:00:00Z");
  const diffDays = Math.round((nextMs - todayMs) / 86_400_000);
  if (diffDays <= 0) return { label: "Due today", tone: "urgent" };
  if (diffDays === 1) return { label: "Tomorrow", tone: "urgent" };
  if (diffDays <= 7) return { label: `In ${diffDays} days`, tone: "soon" };
  if (diffDays <= 30) return { label: `In ${diffDays} days`, tone: "calm" };
  const months = Math.round(diffDays / 30.4375);
  if (months < 12) {
    return { label: months === 1 ? "In 1 month" : `In ${months} months`, tone: "calm" };
  }
  return { label: formatLongIsoDate(nextChargeIso), tone: "calm" };
}

export function parseChatConfirmationIntent(
  rawText: string,
): "confirm" | "reject" | null {
  const clean = rawText
    .trim()
    .toLowerCase()
    .replace(/[!.,?]+$/g, "")
    .replace(/\s+/g, " ");
  if (!clean) return null;

  if (
    /^(yes|y|yep|yeah|sure|ok|okay|do it|confirm|confirm it|yes,?\s*confirm|yes,?\s*confirm it|yes,?\s*save|yes,?\s*save it|apply|apply it)$/.test(
      clean,
    )
  ) {
    return "confirm";
  }
  if (
    /^(no|nope|reject|reject it|cancel|discard|discard it|skip|skip it|don't save|dont save|no thanks|nah)$/.test(
      clean,
    )
  ) {
    return "reject";
  }
  return null;
}

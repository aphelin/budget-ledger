"use client";

import { useEffect, useId, useMemo, useRef, useState, type CSSProperties } from "react";
import { convertDecimal, currencyMinorUnits, quantizeDecimal, unitRateMillionths } from "@/lib/money";
import { GlassSelect, type GlassSelectOption } from "./glass-select";
import { CurrencyFxIcon } from "./nav-icons";
import "@/app/landing.css";

export const DEFAULT_RATES_TO_USD: Record<string, number> = {
  USD: 1.0,
  EUR: 1.08,
  GBP: 1.27,
  GEL: 0.37,
  CHF: 1.13,
  JPY: 0.0067,
  CAD: 0.74,
  AUD: 0.66,
  NZD: 0.61,
  SEK: 0.096,
  NOK: 0.094,
  DKK: 0.145,
  PLN: 0.252,
  CZK: 0.043,
  HUF: 0.0027,
  RON: 0.217,
  TRY: 0.029,
  ILS: 0.275,
  AED: 0.272294,
  SAR: 0.266667,
  INR: 0.0119,
  SGD: 0.745,
  HKD: 0.1282,
  CNY: 0.1385,
  KRW: 0.00073,
  MXN: 0.05,
  BRL: 0.175,
  ZAR: 0.055,
  UAH: 0.024,
  AMD: 0.00258,
  AZN: 0.588235,
  KZT: 0.00205,
  THB: 0.029,
  TWD: 0.031,
};

type CurrencyInfo = {
  symbol: string;
  name: string;
};

const CURRENCY_INFO: Record<string, CurrencyInfo> = {
  USD: { symbol: "$", name: "US Dollar" },
  EUR: { symbol: "€", name: "Euro" },
  GBP: { symbol: "£", name: "British Pound" },
  GEL: { symbol: "₾", name: "Georgian Lari" },
  CHF: { symbol: "CHF", name: "Swiss Franc" },
  JPY: { symbol: "¥", name: "Japanese Yen" },
  CAD: { symbol: "CA$", name: "Canadian Dollar" },
  AUD: { symbol: "A$", name: "Australian Dollar" },
  NZD: { symbol: "NZ$", name: "New Zealand Dollar" },
  SEK: { symbol: "kr", name: "Swedish Krona" },
  NOK: { symbol: "kr", name: "Norwegian Krone" },
  DKK: { symbol: "kr", name: "Danish Krone" },
  PLN: { symbol: "zł", name: "Polish Zloty" },
  CZK: { symbol: "Kč", name: "Czech Koruna" },
  HUF: { symbol: "Ft", name: "Hungarian Forint" },
  RON: { symbol: "lei", name: "Romanian Leu" },
  TRY: { symbol: "₺", name: "Turkish Lira" },
  ILS: { symbol: "₪", name: "Israeli Shekel" },
  AED: { symbol: "AED", name: "UAE Dirham" },
  SAR: { symbol: "SAR", name: "Saudi Riyal" },
  INR: { symbol: "₹", name: "Indian Rupee" },
  SGD: { symbol: "S$", name: "Singapore Dollar" },
  HKD: { symbol: "HK$", name: "Hong Kong Dollar" },
  CNY: { symbol: "¥", name: "Chinese Yuan" },
  KRW: { symbol: "₩", name: "South Korean Won" },
  MXN: { symbol: "MX$", name: "Mexican Peso" },
  BRL: { symbol: "R$", name: "Brazilian Real" },
  ZAR: { symbol: "R", name: "South African Rand" },
  UAH: { symbol: "₴", name: "Ukrainian Hryvnia" },
  AMD: { symbol: "֏", name: "Armenian Dram" },
  AZN: { symbol: "₼", name: "Azerbaijani Manat" },
  KZT: { symbol: "₸", name: "Kazakhstani Tenge" },
  THB: { symbol: "฿", name: "Thai Baht" },
  TWD: { symbol: "NT$", name: "New Taiwan Dollar" },
};

export const CURRENCY_SELECT_OPTIONS: GlassSelectOption[] = Object.keys(
  DEFAULT_RATES_TO_USD,
).map((code) => {
  const info = CURRENCY_INFO[code];
  const sym = info ? info.symbol : code;
  const label = sym === code ? code : `${code} · ${sym}`;
  return {
    value: code,
    label,
    hint: info?.name ?? code,
  };
});

export const SUPPORTED_CURRENCY_COUNT = Object.keys(DEFAULT_RATES_TO_USD).length;

export function isSupportedCurrency(
  currency: string | null | undefined,
  rates?: Record<string, number>,
): boolean {
  const code = (currency ?? "").trim().toUpperCase();
  if (!/^[A-Z]{3}$/.test(code)) return false;
  if (rates && Object.prototype.hasOwnProperty.call(rates, code)) {
    const val = Number(rates[code]);
    if (Number.isFinite(val) && val > 0) return true;
  }
  return Object.prototype.hasOwnProperty.call(DEFAULT_RATES_TO_USD, code);
}

function resolveRateToUsdStrict(
  currency: string,
  rates?: Record<string, number>,
): number | null {
  const code = currency.trim().toUpperCase();
  if (!code) return null;
  if (rates && Object.prototype.hasOwnProperty.call(rates, code)) {
    const val = Number(rates[code]);
    if (Number.isFinite(val) && val > 0) return val;
  }
  const fallback = DEFAULT_RATES_TO_USD[code];
  return typeof fallback === "number" && fallback > 0 ? fallback : null;
}

function resolveRateToUsd(
  currency: string,
  rates?: Record<string, number>,
): number {
  return resolveRateToUsdStrict(currency, rates) ?? 1;
}

export function getUnitRateClientStrict(
  from: string,
  to: string,
  rates?: Record<string, number>,
): number | null {
  const src = from.trim().toUpperCase();
  const dst = to.trim().toUpperCase();
  if (!src || !dst) return null;
  const srcUsd = resolveRateToUsdStrict(src, rates);
  const dstUsd = resolveRateToUsdStrict(dst, rates);
  if (srcUsd === null || dstUsd === null) return null;
  if (src === dst) return 1;
  const millionths = unitRateMillionths(srcUsd, dstUsd);
  return millionths === null ? null : Number(millionths) / 1_000_000;
}

/** Converts a decimal string exactly as the API does, rounded to the target's ISO minor units. */
export function convertDecimalAmountStrict(
  amount: string,
  from: string,
  to: string,
  rates?: Record<string, number>,
): string | null {
  const src = from.trim().toUpperCase();
  const dst = to.trim().toUpperCase();
  if (!src || !dst) return null;
  const srcUsd = resolveRateToUsdStrict(src, rates);
  const dstUsd = resolveRateToUsdStrict(dst, rates);
  if (srcUsd === null || dstUsd === null) return null;
  const places = currencyMinorUnits(dst);
  if (src === dst) return quantizeDecimal(amount, places);
  return convertDecimal(amount, srcUsd, dstUsd, places);
}

export function convertAmountClientStrict(
  amount: number,
  from: string,
  to: string,
  rates?: Record<string, number>,
): number | null {
  if (!Number.isFinite(amount)) return null;
  const converted = convertDecimalAmountStrict(String(amount), from, to, rates);
  return converted === null ? null : Number(converted);
}

// The non-strict helpers price an unknown code at 1 USD; known codes use the API's exact maths.
export function getUnitRateClient(
  from: string,
  to: string,
  rates?: Record<string, number>,
): number {
  const src = from.trim().toUpperCase();
  const dst = to.trim().toUpperCase();
  if (!src || !dst || src === dst) return 1;
  const millionths = unitRateMillionths(
    resolveRateToUsd(src, rates),
    resolveRateToUsd(dst, rates),
  );
  return millionths === null ? 1 : Number(millionths) / 1_000_000;
}

export function convertAmountClient(
  amount: number,
  from: string,
  to: string,
  rates?: Record<string, number>,
): number {
  if (!Number.isFinite(amount)) return 0;
  const src = from.trim().toUpperCase();
  const dst = to.trim().toUpperCase();
  const converted = convertDecimal(
    String(amount),
    resolveRateToUsd(src, rates),
    resolveRateToUsd(dst, rates),
    currencyMinorUnits(dst),
  );
  return converted === null ? 0 : Number(converted);
}

export function formatCurrencyValue(
  amount: number,
  currency: string,
  maximumFractionDigits = currencyMinorUnits(currency),
): string {
  const code = currency.trim().toUpperCase() || "USD";
  const info = CURRENCY_INFO[code];
  const formatted = new Intl.NumberFormat("en-US", {
    minimumFractionDigits: Math.min(2, maximumFractionDigits),
    maximumFractionDigits,
  }).format(Number.isFinite(amount) ? amount : 0);

  if (!info) return `${formatted} ${code}`;
  if (info.symbol === code) return `${code} ${formatted}`;
  if (
    info.symbol.endsWith("$") ||
    info.symbol === "€" ||
    info.symbol === "£" ||
    info.symbol === "₾" ||
    info.symbol === "¥" ||
    info.symbol === "₹" ||
    info.symbol === "₩" ||
    info.symbol === "₺" ||
    info.symbol === "₪" ||
    info.symbol === "₴" ||
    info.symbol === "฿" ||
    info.symbol === "R"
  ) {
    return `${info.symbol}${formatted}`;
  }
  return `${formatted} ${info.symbol}`;
}

function formatCurrencyWithCode(
  amount: number,
  currency: string,
  maximumFractionDigits = currencyMinorUnits(currency),
): string {
  const code = currency.trim().toUpperCase() || "USD";
  const formatted = formatCurrencyValue(amount, code, maximumFractionDigits);
  if (formatted.toUpperCase().includes(code)) {
    return formatted;
  }
  return `${formatted} ${code}`;
}

export type FxConverterProps = {
  baseCurrency?: string;
  rates?: Record<string, number>;
  compact?: boolean;
  initialFrom?: string;
  initialAmount?: string;
  className?: string;
};

const QUICK_CURRENCIES = ["EUR", "GBP", "GEL", "CHF", "JPY", "CAD"] as const;

type ParsedFxAmount = {
  value: number;
  valid: boolean;
  error: string | null;
};

function parseFxAmountInput(raw: string): ParsedFxAmount {
  const compact = raw.replace(/[\s\u00A0\u202F]+/g, "");
  if (!compact) {
    return { value: 0, valid: true, error: null };
  }

  if (/[^0-9.,]/.test(compact)) {
    return { value: 0, valid: false, error: "Enter a valid number (e.g. 1,234.50 or 100,50)." };
  }

  const hasDot = compact.includes(".");
  const hasComma = compact.includes(",");
  let normalized: string | null = null;

  if (hasDot && hasComma) {
    const lastDot = compact.lastIndexOf(".");
    const lastComma = compact.lastIndexOf(",");
    if (lastComma > lastDot) {
      // European format: 1.234,50 or 1.234.567,89
      if (/^\d{1,3}(?:\.\d{3})+(?:,\d*)?$/.test(compact)) {
        normalized = compact.replaceAll(".", "").replace(",", ".");
      }
    } else {
      // US format: 1,234.50 or 1,234,567.89
      if (/^\d{1,3}(?:,\d{3})+(?:\.\d*)?$/.test(compact)) {
        normalized = compact.replaceAll(",", "");
      }
    }
  } else if (hasComma) {
    const commaCount = (compact.match(/,/g) ?? []).length;
    if (commaCount === 1) {
      if (/^\d{1,3},\d{3}$/.test(compact)) {
        // US thousands grouping (e.g. 1,234)
        normalized = compact.replace(",", "");
      } else if (/^(?:\d+,\d*|,\d+)$/.test(compact)) {
        // European decimal comma (e.g. 100,50 or ,50)
        normalized = compact.replace(",", ".");
      }
    } else if (/^\d{1,3}(?:,\d{3})+$/.test(compact)) {
      // Multiple US thousands separators (e.g. 1,234,567)
      normalized = compact.replaceAll(",", "");
    }
  } else if (hasDot) {
    const dotCount = (compact.match(/\./g) ?? []).length;
    if (dotCount === 1) {
      if (/^(?:\d+\.\d*|\.\d+)$/.test(compact)) {
        normalized = compact;
      }
    } else if (/^\d{1,3}(?:\.\d{3})+$/.test(compact)) {
      // Multiple European thousands separators (e.g. 1.234.567)
      normalized = compact.replaceAll(".", "");
    }
  } else if (/^\d+$/.test(compact)) {
    normalized = compact;
  }

  if (normalized === null) {
    return {
      value: 0,
      valid: false,
      error: "Invalid number format. Use one decimal separator (e.g. 1,234.50 or 100,50).",
    };
  }

  const num = Number(normalized);
  if (!Number.isFinite(num) || num < 0) {
    return {
      value: 0,
      valid: false,
      error: "Enter a valid non-negative amount.",
    };
  }

  return { value: num, valid: true, error: null };
}

export function FxConverter({
  baseCurrency = "USD",
  rates,
  compact = false,
  initialFrom,
  initialAmount = "420.00",
  className,
}: FxConverterProps) {
  const normalizedBase = baseCurrency.trim().toUpperCase() || "USD";
  const normalizedInitialFrom = initialFrom?.trim().toUpperCase() || "";
  const defaultFrom =
    normalizedInitialFrom || (normalizedBase === "USD" ? "EUR" : "USD");

  const [amountInput, setAmountInput] = useState<string>(initialAmount);
  const [fromCurrency, setFromCurrency] = useState<string>(defaultFrom);
  const [toCurrency, setToCurrency] = useState<string>(normalizedBase);
  const [swapCount, setSwapCount] = useState<number>(0);
  const [resultPulsing, setResultPulsing] = useState<boolean>(false);

  const converterRootRef = useRef<HTMLDivElement | null>(null);
  const firstRenderRef = useRef<boolean>(true);
  const prevBaseRef = useRef<string>(normalizedBase);
  const prevInitialFromRef = useRef<string>(normalizedInitialFrom);
  const prevInitialAmountRef = useRef<string>(initialAmount);

  useEffect(() => {
    if (prevBaseRef.current !== normalizedBase) {
      prevBaseRef.current = normalizedBase;
      setToCurrency(normalizedBase);
      setFromCurrency((prevFrom) => {
        if (prevFrom === normalizedBase) {
          return normalizedInitialFrom && normalizedInitialFrom !== normalizedBase
            ? normalizedInitialFrom
            : normalizedBase === "USD"
              ? "EUR"
              : "USD";
        }
        return prevFrom;
      });
    }
  }, [normalizedBase, normalizedInitialFrom]);

  useEffect(() => {
    if (prevInitialFromRef.current !== normalizedInitialFrom) {
      prevInitialFromRef.current = normalizedInitialFrom;
      if (normalizedInitialFrom) {
        setFromCurrency(normalizedInitialFrom);
      }
    }
  }, [normalizedInitialFrom]);

  useEffect(() => {
    if (prevInitialAmountRef.current !== initialAmount) {
      prevInitialAmountRef.current = initialAmount;
      setAmountInput(initialAmount);
    }
  }, [initialAmount]);

  const amountId = useId();
  const amountErrorId = useId();
  const fromId = useId();
  const toId = useId();

  const currencyOptions = useMemo<GlassSelectOption[]>(() => {
    if (!rates) return CURRENCY_SELECT_OPTIONS;
    const known = new Set(CURRENCY_SELECT_OPTIONS.map((o) => o.value));
    const extras: GlassSelectOption[] = [];
    for (const rawKey of Object.keys(rates)) {
      const code = rawKey.trim().toUpperCase();
      if (!code || known.has(code)) continue;
      known.add(code);
      extras.push({ value: code, label: code, hint: code });
    }
    return extras.length > 0
      ? [...CURRENCY_SELECT_OPTIONS, ...extras]
      : CURRENCY_SELECT_OPTIONS;
  }, [rates]);

  const parsedAmountState = useMemo(() => parseFxAmountInput(amountInput), [amountInput]);
  const parsedAmount = parsedAmountState.value;
  const amountError = parsedAmountState.error;

  const convertedAmount = useMemo(
    () => convertAmountClient(parsedAmount, fromCurrency, toCurrency, rates),
    [parsedAmount, fromCurrency, toCurrency, rates],
  );

  const unitRate = useMemo(
    () => getUnitRateClient(fromCurrency, toCurrency, rates),
    [fromCurrency, toCurrency, rates],
  );

  const inverseRate = useMemo(
    () => getUnitRateClient(toCurrency, fromCurrency, rates),
    [fromCurrency, toCurrency, rates],
  );

  const fromSymbol = CURRENCY_INFO[fromCurrency]?.symbol ?? fromCurrency;
  const convertedFormatted = formatCurrencyValue(convertedAmount, toCurrency);
  const convertedHasCode = convertedFormatted
    .toUpperCase()
    .includes(toCurrency.trim().toUpperCase());

  // Subtle result pulse whenever conversion math updates after initial paint
  useEffect(() => {
    if (firstRenderRef.current) {
      firstRenderRef.current = false;
      return;
    }
    setResultPulsing(true);
    const timer = window.setTimeout(() => setResultPulsing(false), 260);
    return () => window.clearTimeout(timer);
  }, [convertedAmount, fromCurrency, toCurrency]);

  // Smart viewport + sidebar clamping for compact .fx-popover so it never spills across the sidebar or viewport edges
  useEffect(() => {
    if (!compact || typeof window === "undefined") return;
    const converterEl = converterRootRef.current;
    const popoverEl = converterEl?.closest<HTMLElement>(".fx-popover");
    const anchorEl = popoverEl?.closest<HTMLElement>(".fx-popover-root");
    if (!popoverEl || !anchorEl) return;

    const clampPopover = () => {
      const vw = window.innerWidth;
      if (vw <= 1024) {
        popoverEl.classList.remove("is-align-left");
        popoverEl.style.removeProperty("left");
        popoverEl.style.removeProperty("right");
        return;
      }

      const anchorRect = anchorEl.getBoundingClientRect();
      const popWidth = Math.min(356, Math.max(260, vw - 24));
      const sidebar = document.querySelector<HTMLElement>(".app-sidebar");
      const sidebarRect = sidebar ? sidebar.getBoundingClientRect() : null;
      const sidebarRight =
        sidebarRect && sidebarRect.width > 1 && sidebarRect.right > 0 ? sidebarRect.right : 0;
      const minLeft = sidebarRight + 12;
      const maxRight = vw - 12;

      const rightAlignedLeft = anchorRect.right - popWidth;
      if (rightAlignedLeft < minLeft) {
        popoverEl.classList.add("is-align-left");
        const desiredLeft = Math.max(minLeft, Math.min(anchorRect.left, maxRight - popWidth));
        const offsetLeft = Math.round(desiredLeft - anchorRect.left);
        popoverEl.style.left = `${offsetLeft}px`;
        popoverEl.style.right = "auto";
      } else {
        popoverEl.classList.remove("is-align-left");
        const overflowRight = anchorRect.right - maxRight;
        if (overflowRight > 0) {
          popoverEl.style.right = `${Math.round(overflowRight)}px`;
        } else {
          popoverEl.style.removeProperty("right");
        }
        popoverEl.style.removeProperty("left");
      }
    };

    clampPopover();
    const raf = window.requestAnimationFrame(clampPopover);
    window.addEventListener("resize", clampPopover);
    window.addEventListener("scroll", clampPopover, true);
    return () => {
      window.cancelAnimationFrame(raf);
      window.removeEventListener("resize", clampPopover);
      window.removeEventListener("scroll", clampPopover, true);
      popoverEl.classList.remove("is-align-left");
      popoverEl.style.removeProperty("left");
      popoverEl.style.removeProperty("right");
    };
  }, [compact]);

  function handleSwap() {
    setFromCurrency(toCurrency);
    setToCurrency(fromCurrency);
    setSwapCount((prev) => prev + 1);
  }

  function handleAmountChange(raw: string) {
    if (/^[0-9.,\s]*$/.test(raw)) {
      setAmountInput(raw);
    }
  }

  return (
    <div
      ref={converterRootRef}
      className={
        "fx-converter" +
        (compact ? " is-compact" : "") +
        (className ? " " + className : "")
      }
    >
      <div className="fx-converter-head">
        <div className="fx-converter-title-group">
          <h3
            className={"fx-converter-title" + (!compact ? " fx-converter-title-row" : "")}
            style={
              !compact
                ? { display: "inline-flex", alignItems: "center", gap: "0.45rem" }
                : undefined
            }
          >
            {!compact && <CurrencyFxIcon size={17} className="fx-converter-title-icon" />}
            <span>Currency converter</span>
          </h3>
          <p className="fx-converter-sub">
            Reference FX rates against {normalizedBase}
          </p>
        </div>
        <span className="fx-base-pill">Base · {normalizedBase}</span>
      </div>

      {!compact && (
        <div className="fx-quick-row" role="group" aria-label="Quick source currency">
          {QUICK_CURRENCIES.map((code) => {
            const active = fromCurrency === code;
            return (
              <button
                key={code}
                type="button"
                className={"fx-quick-chip" + (active ? " is-active" : "")}
                aria-pressed={active}
                onClick={() => {
                  setFromCurrency(code);
                  if (toCurrency === code) {
                    setToCurrency(normalizedBase === code ? "USD" : normalizedBase);
                  }
                }}
              >
                {code}
              </button>
            );
          })}
        </div>
      )}

      <div className="fx-field-block">
        <label htmlFor={amountId} className="fx-label">
          Amount
        </label>
        <div className="fx-amount-wrap">
          {fromSymbol !== fromCurrency && (
            <span className="fx-amount-prefix" aria-hidden="true">
              {fromSymbol}
            </span>
          )}
          <input
            id={amountId}
            type="text"
            inputMode="decimal"
            className="fx-amount-input"
            value={amountInput}
            onChange={(e) => handleAmountChange(e.target.value)}
            placeholder="0.00"
            aria-label="Amount to convert"
            aria-invalid={Boolean(amountError) || undefined}
            aria-describedby={amountError ? amountErrorId : undefined}
          />
          <span className="fx-amount-code">{fromCurrency}</span>
        </div>
        {amountError && (
          <p
            id={amountErrorId}
            className="msg-error"
            role="alert"
            style={{ marginTop: "0.35rem", marginBottom: 0, fontSize: "0.82rem" }}
          >
            {amountError}
          </p>
        )}
      </div>

      <div className="fx-pair-grid">
        <div className="fx-select-col">
          <label htmlFor={fromId} className="fx-label">
            From
          </label>
          <GlassSelect
            id={fromId}
            ariaLabel="From currency"
            value={fromCurrency}
            options={currencyOptions}
            onChange={setFromCurrency}
            compact={compact}
          />
        </div>

        <button
          type="button"
          className="fx-swap-btn"
          style={
            { "--fx-swap-deg": `${swapCount * 180}deg` } as CSSProperties
          }
          onClick={handleSwap}
          aria-label={`Swap ${fromCurrency} and ${toCurrency}`}
          title="Swap currencies"
        >
          <svg
            className="fx-swap-icon"
            width="17"
            height="17"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.9"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M4 8h16m0 0-3.5-3.5M20 8l-3.5 3.5" />
            <path d="M20 16H4m0 0 3.5-3.5M4 16l3.5 3.5" />
          </svg>
        </button>

        <div className="fx-select-col">
          <label htmlFor={toId} className="fx-label">
            To
          </label>
          <GlassSelect
            id={toId}
            ariaLabel="To currency"
            value={toCurrency}
            options={currencyOptions}
            onChange={setToCurrency}
            compact={compact}
          />
        </div>
      </div>

      <div className="fx-result-band" aria-live="polite">
        <div className="fx-result-top">
          <span className="fx-result-caption">Converted total</span>
          <span className="fx-result-source">
            {parsedAmountState.valid
              ? formatCurrencyWithCode(parsedAmount, fromCurrency)
              : "Invalid amount"}
          </span>
        </div>
        <div className="fx-result-main">
          <span
            className={"fx-result-figure" + (resultPulsing ? " is-pulsing" : "")}
          >
            {parsedAmountState.valid ? convertedFormatted : "—"}
          </span>
          {parsedAmountState.valid && !convertedHasCode && (
            <span className="fx-result-code">{toCurrency}</span>
          )}
        </div>
        <div className="fx-rate-footer">
          <span className="fx-rate-line">
            1 {fromCurrency} ={" "}
            {formatCurrencyWithCode(unitRate, toCurrency, unitRate < 0.1 ? 6 : 4)}
          </span>
          {!compact && (
            <span className="fx-rate-inverse">
              1 {toCurrency} ={" "}
              {formatCurrencyWithCode(
                inverseRate,
                fromCurrency,
                inverseRate < 0.1 ? 6 : 4,
              )}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

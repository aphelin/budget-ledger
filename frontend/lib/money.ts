// ISO 4217 exponents that differ from the usual two decimals.
const MINOR_UNIT_EXCEPTIONS: Record<string, number> = {
  BHD: 3,
  BIF: 0,
  CLF: 4,
  CLP: 0,
  DJF: 0,
  GNF: 0,
  IQD: 3,
  ISK: 0,
  JOD: 3,
  JPY: 0,
  KMF: 0,
  KRW: 0,
  KWD: 3,
  LYD: 3,
  OMR: 3,
  PYG: 0,
  RWF: 0,
  TND: 3,
  UGX: 0,
  UYI: 0,
  UYW: 4,
  VND: 0,
  VUV: 0,
  XAF: 0,
  XOF: 0,
  XPF: 0,
};

const RATE_PLACES = 6;
const DECIMAL_RE = /^([+-]?)(\d*)(?:\.(\d*))?$/;

export function currencyMinorUnits(currency: string | null | undefined): number {
  const code = (currency ?? "").trim().toUpperCase();
  return MINOR_UNIT_EXCEPTIONS[code] ?? 2;
}

function pow10(places: number): bigint {
  return 10n ** BigInt(places);
}

// Ties round away from zero, like ROUND_HALF_UP in backend/ledger/fx.py and PostgreSQL's
// round(), so an amount rounded here equals the one the API converts, stores and totals.
function divideHalfUp(numerator: bigint, denominator: bigint): bigint {
  const negative = (numerator < 0n) !== (denominator < 0n);
  const n = numerator < 0n ? -numerator : numerator;
  const d = denominator < 0n ? -denominator : denominator;
  const quotient = n / d + ((n % d) * 2n >= d ? 1n : 0n);
  return negative ? -quotient : quotient;
}

type ScaledDecimal = { units: bigint; places: number };

export function parseDecimal(text: string): ScaledDecimal | null {
  const match = DECIMAL_RE.exec(text.trim());
  if (!match) return null;
  const [, sign, whole, fraction = ""] = match;
  if (!whole && !fraction) return null;
  const magnitude = BigInt((whole || "0") + fraction);
  return { units: sign === "-" ? -magnitude : magnitude, places: fraction.length };
}

function formatScaled(units: bigint, places: number): string {
  const negative = units < 0n;
  const digits = (negative ? -units : units).toString().padStart(places + 1, "0");
  const whole = digits.slice(0, digits.length - places);
  const fraction = places > 0 ? "." + digits.slice(digits.length - places) : "";
  return (negative ? "-" : "") + whole + fraction;
}

function rescale(value: ScaledDecimal, places: number): bigint {
  if (value.places <= places) return value.units * pow10(places - value.places);
  return divideHalfUp(value.units, pow10(value.places - places));
}

export function quantizeDecimal(amount: string, places: number): string | null {
  const parsed = parseDecimal(amount);
  return parsed ? formatScaled(rescale(parsed, places), places) : null;
}

// Reference rates are published with six decimals, so a rate is an exact count of millionths.
function rateToMillionths(rateToUsd: number): bigint | null {
  if (!Number.isFinite(rateToUsd) || rateToUsd <= 0) return null;
  return BigInt(Math.round(rateToUsd * 10 ** RATE_PLACES));
}

// Mirrors backend/ledger/fx.py rate_between: source/target rounded to six places.
export function unitRateMillionths(fromRateToUsd: number, toRateToUsd: number): bigint | null {
  const from = rateToMillionths(fromRateToUsd);
  const to = rateToMillionths(toRateToUsd);
  if (from === null || to === null) return null;
  return divideHalfUp(from * pow10(RATE_PLACES), to);
}

// Mirrors backend/ledger/fx.py convert_amount: amount * source / target as one exact division,
// rounded once to the target's minor units. Multiplying by the six-place rate instead would
// carry that rate's rounding error into large amounts and disagree with the API.
export function convertDecimal(
  amount: string,
  fromRateToUsd: number,
  toRateToUsd: number,
  places: number,
): string | null {
  const parsed = parseDecimal(amount);
  const from = rateToMillionths(fromRateToUsd);
  const to = rateToMillionths(toRateToUsd);
  if (!parsed || from === null || to === null) return null;
  const units = divideHalfUp(parsed.units * from * pow10(places), to * pow10(parsed.places));
  return formatScaled(units, places);
}

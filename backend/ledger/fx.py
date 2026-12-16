"""Precision ISO-4217 foreign-exchange reference rates and conversion helpers."""

import logging
from decimal import ROUND_HALF_UP, Decimal

logger = logging.getLogger(__name__)

RATE_QUANT = Decimal("0.000001")
UNIT_RATE = Decimal("1.000000")
ZERO_RATE = Decimal("0.000000")
RATES_SNAPSHOT_DATE = "2026-12-01"
# Half-up matches PostgreSQL's round() for positive numerics, so amounts rounded in SQL
# aggregates and in Python agree to the minor unit.
ROUNDING = ROUND_HALF_UP
DEFAULT_MINOR_UNIT = 2

# Value of 1 unit of each ISO-4217 currency expressed in USD.
RATES_TO_USD: dict[str, Decimal] = {
    "USD": Decimal("1.000000"),
    "EUR": Decimal("1.080000"),
    "GBP": Decimal("1.270000"),
    "GEL": Decimal("0.370000"),
    "CHF": Decimal("1.130000"),
    "JPY": Decimal("0.006700"),
    "CAD": Decimal("0.740000"),
    "AUD": Decimal("0.660000"),
    "NZD": Decimal("0.610000"),
    "SEK": Decimal("0.096000"),
    "NOK": Decimal("0.094000"),
    "DKK": Decimal("0.145000"),
    "PLN": Decimal("0.252000"),
    "CZK": Decimal("0.043000"),
    "HUF": Decimal("0.002700"),
    "RON": Decimal("0.217000"),
    "TRY": Decimal("0.029000"),
    "ILS": Decimal("0.275000"),
    "AED": Decimal("0.272294"),
    "SAR": Decimal("0.266667"),
    "INR": Decimal("0.011900"),
    "SGD": Decimal("0.745000"),
    "HKD": Decimal("0.128200"),
    "CNY": Decimal("0.138500"),
    "KRW": Decimal("0.000730"),
    "MXN": Decimal("0.050000"),
    "BRL": Decimal("0.175000"),
    "ZAR": Decimal("0.055000"),
    "UAH": Decimal("0.024000"),
    "AMD": Decimal("0.002580"),
    "AZN": Decimal("0.588235"),
    "KZT": Decimal("0.002050"),
    "THB": Decimal("0.029000"),
    "TWD": Decimal("0.031000"),
}

# ISO 4217 minor-unit exponents for supported codes that do not use two decimals.
MINOR_UNITS: dict[str, int] = {"JPY": 0, "KRW": 0}


def minor_unit(currency: str) -> int:
    """Return the ISO 4217 minor-unit exponent of ``currency`` (2 for unlisted codes)."""
    return MINOR_UNITS.get(currency.strip().upper(), DEFAULT_MINOR_UNIT)


def quantize_money(amount: Decimal, currency: str) -> Decimal:
    """Round ``amount`` half-up to the minor unit of ``currency``."""
    return amount.quantize(Decimal(1).scaleb(-minor_unit(currency)), rounding=ROUNDING)


def to_usd(currency: str) -> Decimal | None:
    """Return the USD value of 1 unit of ``currency``, or None if unsupported."""
    return RATES_TO_USD.get(currency.strip().upper())


def is_supported_currency(currency: str) -> bool:
    """Return True if ``currency`` is in the supported reference FX table."""
    return to_usd(currency) is not None


def supported_currencies_text() -> str:
    """Return a comma-separated list of supported ISO-4217 currency codes."""
    return ", ".join(RATES_TO_USD.keys())


def rate_between(source_currency: str, target_currency: str) -> Decimal:
    """Return the conversion rate from ``source_currency`` to ``target_currency``."""
    source = source_currency.strip().upper()
    target = target_currency.strip().upper()
    src_usd = RATES_TO_USD.get(source)
    tgt_usd = RATES_TO_USD.get(target)
    if src_usd is None:
        raise ValueError(
            f"Unsupported currency: {source}. Supported currencies: {supported_currencies_text()}."
        )
    if tgt_usd is None or tgt_usd == 0:
        raise ValueError(
            f"Unsupported currency: {target}. Supported currencies: {supported_currencies_text()}."
        )
    if source == target:
        return UNIT_RATE
    return (src_usd / tgt_usd).quantize(RATE_QUANT, rounding=ROUNDING)


def _convert(amount: Decimal, source: str, target: str) -> Decimal:
    # One division at full precision: multiplying by the 6-decimal display rate would
    # compound its rounding error into large amounts.
    return quantize_money(amount * RATES_TO_USD[source] / RATES_TO_USD[target], target)


def convert_amount(amount: Decimal, source_currency: str, target_currency: str) -> Decimal:
    """Convert ``amount`` into ``target_currency``, rounded to that currency's minor unit."""
    source = source_currency.strip().upper()
    target = target_currency.strip().upper()
    rate_between(source, target)
    return _convert(amount, source, target)


def safe_rate_and_convert(
    amount: Decimal, source_currency: str, target_currency: str
) -> tuple[Decimal, Decimal]:
    """Convert ``amount`` safely, falling back to zero instead of raising on legacy unsupported rows."""
    source = source_currency.strip().upper()
    target = target_currency.strip().upper()
    if not is_supported_currency(source) or not is_supported_currency(target):
        logger.warning(
            "Skipping FX conversion for unsupported currency pair %s -> %s",
            source,
            target,
        )
        return quantize_money(Decimal(0), target), ZERO_RATE
    return _convert(amount, source, target), rate_between(source, target)


def fx_payload(base_currency: str) -> dict[str, object]:
    """Return the JSON-serializable payload for ``GET /api/fx``."""
    return {
        "base_currency": base_currency.strip().upper(),
        "rates_snapshot_date": RATES_SNAPSHOT_DATE,
        "rates_to_usd": {code: str(rate) for code, rate in RATES_TO_USD.items()},
        "supported_currencies": list(RATES_TO_USD.keys()),
        "minor_units": {code: minor_unit(code) for code in RATES_TO_USD},
    }

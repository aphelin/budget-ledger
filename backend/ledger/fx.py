"""Precision ISO-4217 foreign-exchange reference rates and conversion helpers."""

import logging
from decimal import Decimal

logger = logging.getLogger(__name__)

RATE_QUANT = Decimal("0.000001")
MONEY_QUANT = Decimal("0.01")
UNIT_RATE = Decimal("1.000000")
ZERO_RATE = Decimal("0.000000")
ZERO_MONEY = Decimal("0.00")
RATES_SNAPSHOT_DATE = "2026-12-01"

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
    return (src_usd / tgt_usd).quantize(RATE_QUANT)


def convert_amount(amount: Decimal, source_currency: str, target_currency: str) -> Decimal:
    """Convert ``amount`` from ``source_currency`` to ``target_currency`` rounded to 2 decimals."""
    source = source_currency.strip().upper()
    target = target_currency.strip().upper()
    rate = rate_between(source, target)
    if source == target:
        return amount.quantize(MONEY_QUANT)
    return (amount * rate).quantize(MONEY_QUANT)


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
        return ZERO_MONEY, ZERO_RATE
    rate = rate_between(source, target)
    if source == target:
        return amount.quantize(MONEY_QUANT), rate
    return (amount * rate).quantize(MONEY_QUANT), rate


def fx_payload(base_currency: str) -> dict[str, object]:
    """Return the JSON-serializable payload for ``GET /api/fx``."""
    return {
        "base_currency": base_currency.strip().upper(),
        "rates_snapshot_date": RATES_SNAPSHOT_DATE,
        "rates_to_usd": {code: str(rate) for code, rate in RATES_TO_USD.items()},
        "supported_currencies": list(RATES_TO_USD.keys()),
    }

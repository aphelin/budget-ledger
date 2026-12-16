"""Summary filters and totals, plus an emulator of the SQL totals for fake-pool tests.

``emulate_summary_totals`` answers the totals statements of ``db.summarize_range`` and
``db.summarize_all_time`` from plain entry rows. ``test_money_pg.py`` checks it against
PostgreSQL so the fakes cannot drift from the real SQL.
"""

from contextlib import nullcontext
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from ledger import auth, db

_MONEY = ("income", "expenses", "open_income", "open_expenses")


def _in_scope(row: dict, params: dict) -> bool:
    if "user_id" in row and row["user_id"] != params["user_id"]:
        return False
    category = str(row["category"]).lower()
    if params.get("category") is not None and category != params["category"].lower():
        return False
    if params.get("categories") is not None and category not in params["categories"]:
        return False
    vendor = params.get("vendor")
    return vendor is None or vendor.lower() in str(row["counterparty"]).lower()


def _base_amount(row: dict, params: dict) -> Decimal:
    rates = dict(zip(params["fx_codes"], params["fx_usd"], strict=True))
    source_usd = rates.get(str(row["currency"]).upper())
    if source_usd is None or params["target_usd"] is None:
        return Decimal(0)
    quantum = Decimal(1).scaleb(-params["target_scale"])
    converted = Decimal(row["amount"]) * source_usd / params["target_usd"]
    return converted.quantize(quantum, rounding=ROUND_HALF_UP)


def _empty_group() -> dict:
    return {**dict.fromkeys(_MONEY, Decimal(0)), "count": 0, "dates": []}


def emulate_summary_totals(sql: str, params: dict | None, rows: list[dict]) -> list[dict] | None:
    """Return what PostgreSQL returns for a summary totals statement, or None for other SQL."""
    if params is None or "GROUPING SETS" not in sql:
        return None
    all_time = "month_start" in sql
    groups: dict[tuple, dict] = {}
    for row in rows:
        if not _in_scope(row, params):
            continue
        paid_on = row.get("paid_on")
        category = str(row["category"]).lower()
        if all_time:
            settled = row["status"] == "paid"
            effective_on = paid_on or row["issued_on"]
            keys = [("month", effective_on.replace(day=1)), ("category", category)]
        else:
            settled = paid_on is not None and params["start"] <= paid_on <= params["end"]
            outstanding = row["issued_on"] <= params["end"] and (
                paid_on is None or paid_on > params["end"]
            )
            if not (settled or outstanding):
                continue
            effective_on = paid_on or row["issued_on"]
            keys = [("category", category)]
        amount = _base_amount(row, params)
        prefix = "" if settled else "open_"
        bucket = prefix + ("income" if row["direction"] == "income" else "expenses")
        for key in [*keys, ("total", None)]:
            group = groups.setdefault(key, _empty_group())
            group[bucket] += amount
            group["count"] += 1
            group["dates"].append(effective_on)
    groups.setdefault(("total", None), _empty_group())

    result = []
    order = {"month": 0, "category": 1, "total": 2}
    for (kind, value), group in sorted(
        groups.items(), key=lambda item: (order[item[0][0]], str(item[0][1]))
    ):
        money = {name: group[name] for name in _MONEY}
        if all_time:
            result.append(
                {
                    "month_start": value if kind == "month" else None,
                    "category": value if kind == "category" else None,
                    "by_month": kind == "month",
                    "by_category": kind == "category",
                    "first_on": min(group["dates"], default=None),
                    "last_on": max(group["dates"], default=None),
                    "count": group["count"],
                    **money,
                }
            )
        else:
            result.append(
                {
                    "category": value,
                    "is_total": kind == "total",
                    "count": group["count"],
                    **money,
                }
            )
    return result


def entries_pool(rows: list[dict], captured: list[tuple[str, dict]] | None = None):
    """A pool whose entry queries return ``rows`` and whose totals queries are emulated."""

    def execute(sql, params=None):
        if captured is not None:
            captured.append((sql, params))
        totals = emulate_summary_totals(sql, params, rows)
        result = totals if totals is not None else rows
        return SimpleNamespace(fetchall=lambda: result, fetchone=lambda: None)

    return SimpleNamespace(connection=lambda: nullcontext(SimpleNamespace(execute=execute)))


def _row(counterparty: str, category: str, amount: str, currency: str, paid_on, **extra) -> dict:
    return {
        "id": uuid4(),
        "document_id": uuid4(),
        "direction": "expense",
        "status": "paid" if paid_on else "open",
        "counterparty": counterparty,
        "reference": None,
        "description": f"{category} at {counterparty}",
        "category": category,
        "amount": Decimal(amount),
        "currency": currency,
        "issued_on": paid_on or date(2026, 12, 8),
        "paid_on": paid_on,
        "evidence": None,
        **extra,
    }


def test_summaries_default_to_no_vendor_or_categories_filter():
    captured: list[tuple[str, dict]] = []
    pool = entries_pool([], captured)
    db.summarize(pool, "2026-12", currency="USD", user_id=auth.DEMO_USER_ID)
    db.summarize_all_time(pool, currency="USD", user_id=auth.DEMO_USER_ID)
    params = [p for _sql, p in captured if p is not None]
    assert params and all(p["vendor"] is None and p["categories"] is None for p in params)


def test_vendor_and_categories_filters_are_normalised_into_the_sql_parameters():
    captured: list[tuple[str, dict]] = []
    pool = entries_pool([], captured)
    db.summarize_range(
        pool,
        date(2026, 12, 1),
        date(2026, 12, 31),
        currency="USD",
        vendor="  Shell ",
        categories=["Fuel", " groceries ", ""],
        user_id=auth.DEMO_USER_ID,
    )
    params = captured[-1][1]
    assert params["vendor"] == "Shell"
    assert params["categories"] == ["fuel", "groceries"]
    assert "strpos(lower(e.counterparty), lower(%(vendor)s))" in captured[-1][0]
    assert "lower(e.category) = ANY (%(categories)s::text[])" in captured[-1][0]


def test_a_lone_category_string_is_refused_instead_of_filtering_on_its_letters():
    pool = entries_pool([], [])
    with pytest.raises(TypeError, match="list of category names"):
        db.summarize(pool, "2026-12", currency="USD", categories="fuel", user_id=auth.DEMO_USER_ID)
    with pytest.raises(TypeError, match="list of category names"):
        db.summarize_all_time(pool, currency="USD", categories="fuel", user_id=auth.DEMO_USER_ID)


def test_multi_category_question_gets_a_sql_grand_total_and_breakdown():
    rows = [
        _row("Shell", "fuel", "60.00", "EUR", date(2026, 12, 3)),
        _row("Carrefour", "groceries", "87.45", "USD", date(2026, 12, 5)),
        _row("Shell Cafe", "dining", "12.00", "USD", date(2026, 12, 6)),
    ]
    summary = db.summarize(
        entries_pool(
            rows,
        ), "2026-12", currency="USD", categories=["fuel", "groceries"], user_id=auth.DEMO_USER_ID
    )
    assert summary["expenses"] == "152.25"
    assert {item["category"]: item["expenses"] for item in summary["category_breakdown"]} == {
        "fuel": "64.80",
        "groceries": "87.45",
    }

    by_vendor = db.summarize_all_time(
        entries_pool(rows),
        currency="USD",
        vendor="shell",
        user_id=auth.DEMO_USER_ID,
    )
    assert by_vendor["expenses"] == "76.80"
    assert [item["category"] for item in by_vendor["category_breakdown"]] == ["dining", "fuel"]
    assert [m["month"] for m in by_vendor["monthly_breakdown"]] == ["2026-12"]

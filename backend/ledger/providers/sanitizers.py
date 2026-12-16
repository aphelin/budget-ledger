"""JSON repair for model replies and lenient coercion of draft and narrative payloads."""

from __future__ import annotations

import json
from typing import Any, TypeVar

from pydantic import BaseModel

from .fields import _clean_amount, _clean_currency, _clean_date, _clean_str
from .recurring import _sanitize_recurring_fields

Structured = TypeVar("Structured", bound=BaseModel)


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Unsupported JSON constant: {token}")


def _arguments(value: object) -> dict | None:
    if isinstance(value, str):
        try:
            value = json.loads(value, parse_constant=_reject_json_constant)
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def _strip_think_blocks(content: str) -> str:
    """Remove <think>...</think> reasoning blocks in linear O(N) time.

    An unclosed block is dropped to the end, so JSON quoted inside the reasoning is never
    mistaken for the answer.
    """
    if "<think>" not in content:
        return content
    parts: list[str] = []
    cursor = 0
    while (start := content.find("<think>", cursor)) != -1:
        parts.append(content[cursor:start])
        end = content.find("</think>", start + 7)
        if end == -1:
            return "".join(parts)
        cursor = end + 8
    parts.append(content[cursor:])
    return "".join(parts)


def _strip_json_wrappers(content: str) -> str:
    cleaned = _strip_think_blocks(content).strip()
    if cleaned.startswith("```") and cleaned.endswith("```") and len(cleaned) >= 6:
        inner = cleaned[3:-3]
        if inner[:4].lower() == "json" and (len(inner) == 4 or inner[4].isspace()):
            inner = inner[4:]
        cleaned = inner.strip()
    return cleaned


def _load_json_object(content: str) -> dict[str, Any]:
    """Parse the JSON object in a model reply, tolerating fences and prose around it."""
    cleaned = _strip_json_wrappers(content)
    try:
        data = json.loads(cleaned, parse_constant=_reject_json_constant)
    except ValueError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise
        data = json.loads(cleaned[start : end + 1], parse_constant=_reject_json_constant)
    if not isinstance(data, dict):
        raise ValueError("The structured reply is not a JSON object.")
    return data


def _sanitize_draft_payload(data: dict[str, Any]) -> dict[str, Any]:
    raw_dir = (_clean_str(data.get("direction"), 32) or "").casefold()
    if raw_dir in {"expense", "outflow", "debit", "cost", "bill"}:
        direction = "expense"
    elif raw_dir in {"income", "inflow", "credit", "revenue"}:
        direction = "income"
    else:
        direction = None

    raw_status = (_clean_str(data.get("status"), 32) or "").casefold()
    if raw_status in {"paid", "settled", "completed"}:
        status = "paid"
    elif raw_status in {"open", "unpaid", "due", "pending", "overdue", "outstanding"}:
        status = "open"
    else:
        status = None

    paid_on = _clean_date(data.get("paid_on"))
    if status == "open":
        paid_on = None
    elif status is None and paid_on is not None:
        status = "paid"

    category = _clean_str(data.get("category"), 160)
    amount = _clean_amount(data.get("amount"))
    if amount is not None and amount < 0:
        # A negative total is either money coming back (a refund or credit note) or a bank-
        # style debit. Only a refund category settles which; otherwise the reviewer chooses.
        amount = -amount
        direction = "income" if (category or "").casefold() == "refund" else None

    return {
        "direction": direction,
        "status": status,
        "counterparty": _clean_str(data.get("counterparty"), 160),
        "reference": _clean_str(data.get("reference"), 160),
        "description": _clean_str(data.get("description"), 1000),
        "category": category,
        "amount": amount,
        "currency": _clean_currency(data.get("currency")),
        "issued_on": _clean_date(data.get("issued_on")),
        "paid_on": paid_on,
        "evidence": _clean_str(data.get("evidence"), 1000),
        **_sanitize_recurring_fields(data),
    }


def _sanitize_narrative_payload(data: dict[str, Any]) -> dict[str, Any]:
    raw_answer = data.get("answer")
    answer = raw_answer.strip()[:4000] if isinstance(raw_answer, str) else raw_answer
    raw_citations = data.get("citations")
    citations: list[int] = []
    if isinstance(raw_citations, list):
        citations = list(
            dict.fromkeys(item for item in raw_citations if type(item) is int)
        )[:5]
    return {"answer": answer, "citations": citations}

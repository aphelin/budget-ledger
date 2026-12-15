"""Entry, subscription, and conversation-history matching, disambiguation, and draft extraction."""

from __future__ import annotations

import json
import re
import sys
from datetime import date
from typing import Any
from uuid import UUID

from psycopg_pool import ConnectionPool

from ledger.actions.parsers import (
    _CANCEL_ACK_RE,
    _DMY_DATE_RE,
    _ISO_DATE_RE,
    _clean_sub_target,
    _parse_money,
)
from ledger.actions.schemas import _ISO_CURRENCIES, _action_reply, _format_money
from ledger.db import summarize, summarize_all_time, summarize_range
from ledger.subscriptions import list_subscriptions

_PROPOSED_HISTORY_HEADER_RE = re.compile(
    r"\[Proposed action \((?P<state>pending|cancelled|applied)\):\s*",
    re.IGNORECASE,
)
_KNOWN_MARKER_KEYS = frozenset({
    "type",
    "action_type",
    "counterparty",
    "amount",
    "currency",
    "category",
    "direction",
    "status",
    "issued_on",
    "paid_on",
    "description",
    "reference",
    "monthly_limit",
    "subscription_id",
    "subscription_status",
    "cadence_unit",
    "cadence_interval",
    "cadence_label",
    "schedule_summary",
    "billing_day",
    "billing_month",
    "start_on",
    "next_charge_on",
    "previous_cadence_label",
    "previous_amount",
    "monthly_equivalent",
})
_MAX_MARKER_BODY_LEN = 4096
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")
_STRICT_ISO_DATE_RE = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])$")
_DRAFT_TEXT_LIMITS: dict[str, int] = {
    "counterparty": 160,
    "reference": 160,
    "category": 80,
    "description": 1000,
}

# Target phrase matching patterns
_BULK_ALL_OPEN_BILLS_RE = re.compile(
    r"^(?:all\s+(?:the\s+|my\s+)?(?:unpaid|open|pending)\s+(?:bills?|expenses?|payables?)"
    r"|all\s+(?:of\s+)?(?:them|those|these)|everything)$",
    re.IGNORECASE,
)
_BULK_ALL_OPEN_RECEIVABLES_RE = re.compile(
    r"^all\s+(?:the\s+|my\s+)?(?:unpaid|open|pending)\s+(?:receivables?|income)$",
    re.IGNORECASE,
)
_BULK_ALL_OPEN_ANY_RE = re.compile(
    r"^all\s+(?:the\s+|my\s+)?(?:unpaid|open|pending)(?:\s+(?:items?|invoices?|entries))?$",
    re.IGNORECASE,
)
_PRONOUN_SINGLE_RE = re.compile(
    r"^(?:it|that|this|that\s+bill|that\s+invoice|that\s+entry|that\s+subscription|that\s+plan)$",
    re.IGNORECASE,
)
_NOISE_TARGET_RE = re.compile(
    r"\b(?:the|my|bill|invoice|receipt|entry|transaction|expense|payment|from|to|for)\b",
    re.IGNORECASE,
)
_WILDCARD_DESTRUCTIVE_TARGET_RE = re.compile(
    r"^(?:all(?:\s+(?:of\s+)?(?:my\s+|the\s+)?"
    r"(?:entries|transactions|bills|invoices|receipts|expenses|income|items"
    r"|subscriptions|plans|memberships|recurring(?:\s+(?:charges|plans|bills))?|them|those|these))?"
    r"|everything|every\s+(?:entry|transaction|bill|invoice|receipt|subscription|plan|membership))$",
    re.IGNORECASE,
)


def _clean_target_phrase(raw: str) -> str:
    cleaned = _ISO_DATE_RE.sub("", raw)
    cleaned = _DMY_DATE_RE.sub("", cleaned)
    cleaned = re.sub(r"\b(?:on|for|today|yesterday)\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = _NOISE_TARGET_RE.sub(" ", cleaned)
    cleaned = re.sub(r"[\"'`]+", "", cleaned)
    return " ".join(cleaned.split()).strip()


def _split_targets(raw: str) -> list[str]:
    parts = re.split(r"\s*,\s*|\s+&\s+|\s+\band\b\s+", raw, flags=re.IGNORECASE)
    cleaned = [_clean_target_phrase(part) for part in parts]
    return [part for part in cleaned if part]


def _is_wildcard_destructive_target(*candidates: str | None) -> bool:
    for raw in candidates:
        if raw and _WILDCARD_DESTRUCTIVE_TARGET_RE.match(raw.strip()):
            return True
    return False


def _pkg_callable(name: str, fallback: Any) -> Any:
    """Resolve package-level hook so monkeypatching `ledger.actions.<name>` takes effect."""
    pkg = sys.modules.get(__package__ or "ledger.actions")
    return getattr(pkg, name, fallback) if pkg is not None else fallback


def _unescape_marker_value(value: str) -> str:
    return re.sub(r"\\([|\\\[\]])", r"\1", value).strip()


def _parse_kv_marker_fields(fields_text: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    last_key: str | None = None
    for part in re.split(r"(?<!\\)\|", fields_text):
        if "=" in part:
            k, v = part.split("=", 1)
            k_clean = k.strip().lower()
            if k_clean in _KNOWN_MARKER_KEYS or (
                last_key is None and re.fullmatch(r"[a-z][a-z0-9_]{0,30}", k_clean)
            ):
                v_clean = _unescape_marker_value(v)
                if k_clean == "action_type" and "type" not in parsed:
                    k_clean = "type"
                if v_clean:
                    parsed[k_clean] = v_clean
                last_key = k_clean
                continue
        if last_key is not None:
            continuation = _unescape_marker_value(part)
            prev = parsed.get(last_key, "")
            parsed[last_key] = f"{prev} | {continuation}" if prev else continuation
    return parsed


def _clean_draft_text(value: object, max_len: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = _CONTROL_CHARS_RE.sub(" ", value).strip()
    if not cleaned:
        return None
    return cleaned[:max_len]


def _validate_history_draft(raw: dict[str, str], state: str) -> dict[str, str] | None:
    """Strictly validate a parsed create_entry draft recovered from assistant history."""
    if state not in {"pending", "cancelled"}:
        return None
    if raw.get("type") != "create_entry":
        return None
    parsed_amt = _parse_money(raw.get("amount") or "")
    if parsed_amt is None:
        return None

    validated: dict[str, str] = {
        "type": "create_entry",
        "_state": state,
        "amount": str(parsed_amt),
    }

    raw_curr = (raw.get("currency") or "").strip().upper()
    if raw_curr:
        if raw_curr not in _ISO_CURRENCIES:
            return None
        validated["currency"] = raw_curr

    raw_dir = (raw.get("direction") or "").strip().lower()
    if raw_dir:
        if raw_dir not in {"income", "expense"}:
            return None
        validated["direction"] = raw_dir

    raw_status = (raw.get("status") or "").strip().lower()
    if raw_status:
        if raw_status not in {"paid", "open"}:
            return None
        validated["status"] = raw_status

    for date_key in ("issued_on", "paid_on"):
        raw_date = (raw.get(date_key) or "").strip()
        if raw_date:
            if not _STRICT_ISO_DATE_RE.fullmatch(raw_date):
                return None
            try:
                parsed_date = date.fromisoformat(raw_date)
            except ValueError:
                return None
            if not 1900 <= parsed_date.year <= 9998:
                return None
            validated[date_key] = parsed_date.isoformat()

    for text_key, limit in _DRAFT_TEXT_LIMITS.items():
        if raw.get(text_key):
            cleaned_val = _clean_draft_text(raw[text_key], limit)
            if cleaned_val is not None:
                validated[text_key] = cleaned_val

    return validated


def _iter_proposed_action_markers(content: str) -> list[tuple[str, dict[str, str]]]:
    markers: list[tuple[str, dict[str, str]]] = []
    decoder = json.JSONDecoder()
    headers = list(_PROPOSED_HISTORY_HEADER_RE.finditer(content))
    for idx, match in enumerate(headers):
        state = match.group("state").lower()
        body_start = match.end()
        next_limit = headers[idx + 1].start() if idx + 1 < len(headers) else len(content)
        bounded_limit = min(next_limit, body_start + _MAX_MARKER_BODY_LEN)
        if body_start < bounded_limit and content[body_start] == "{":
            try:
                obj, end_pos = decoder.raw_decode(content, body_start)
            except ValueError:
                obj = None
                end_pos = body_start
            if isinstance(obj, dict) and end_pos <= bounded_limit:
                rest = content[end_pos:next_limit].lstrip()
                if rest.startswith("]"):
                    parsed: dict[str, str] = {}
                    for raw_k, raw_v in obj.items():
                        if raw_v is None or isinstance(raw_v, (dict, list)):
                            continue
                        k_clean = str(raw_k).strip().lower()
                        if k_clean == "action_type":
                            k_clean = "type"
                        if k_clean not in _KNOWN_MARKER_KEYS:
                            continue
                        v_clean = str(raw_v).strip()
                        if k_clean and v_clean:
                            parsed[k_clean] = v_clean[:1000]
                    markers.append((state, parsed))
                    continue

        line_end = content.find("\n", body_start, bounded_limit)
        search_end = line_end if line_end != -1 else bounded_limit
        close_idx = -1
        pos = search_end - 1
        while pos >= body_start:
            if content[pos] == "]":
                backslashes = 0
                check = pos - 1
                while check >= body_start and content[check] == "\\":
                    backslashes += 1
                    check -= 1
                if backslashes % 2 == 0:
                    close_idx = pos
                    break
            pos -= 1
        if close_idx == -1:
            continue
        fields_text = content[body_start:close_idx]
        markers.append((state, _parse_kv_marker_fields(fields_text)))
    return markers


def _counterparties_match(candidate: str | None, draft_counterparty: str | None) -> bool:
    a = (candidate or "").casefold().strip()
    b = (draft_counterparty or "").casefold().strip()
    if not a or not b:
        return False
    if a == b:
        return True
    if len(a) >= 2 and (a in b or b in a):
        return True
    a_tokens = [tok for tok in re.split(r"\s+", a) if len(tok) >= 2]
    b_tokens = [tok for tok in re.split(r"\s+", b) if len(tok) >= 2]
    if a_tokens and all(tok in b for tok in a_tokens):
        return True
    if b_tokens and all(tok in a for tok in b_tokens):
        return True
    return False


def _extract_recent_draft_from_history(history: list[dict[str, str]] | None) -> dict[str, str] | None:
    """Return validated fields (plus `_state`) of the most recent unsaved create_entry proposal."""
    if not history:
        return None
    for turn in reversed(history):
        if turn.get("role") != "assistant":
            continue
        content = str(turn.get("content") or "")
        markers = _iter_proposed_action_markers(content)
        if markers:
            for state, parsed in reversed(markers):
                if state == "applied":
                    return None
                if parsed.get("type") == "create_entry":
                    return _validate_history_draft(parsed, state)
            return None
        if _CANCEL_ACK_RE.match(content):
            continue
        return None
    return None


def _entry_is_open(entry: dict, end_date: str | None = None) -> bool:
    status = str(entry.get("status") or "").casefold()
    paid_on = entry.get("paid_on")
    if status == "open" or paid_on is None:
        return True
    if end_date and str(paid_on) > end_date:
        return True
    return False


def _match_entries_by_query(entries: list[dict], needle: str) -> list[dict]:
    low = needle.casefold().strip()
    if not low:
        return []
    exact: list[dict] = []
    substring: list[dict] = []
    tokens = [tok for tok in re.split(r"\s+", low) if len(tok) >= 2]
    for entry in entries:
        cp = str(entry.get("counterparty") or "").casefold().strip()
        ref = str(entry.get("reference") or "").casefold().strip()
        desc = str(entry.get("description") or "").casefold().strip()
        if low in {cp, ref}:
            exact.append(entry)
        elif low in cp or (ref and low in ref) or (len(low) >= 4 and low in desc):
            substring.append(entry)
        elif tokens and all(tok in cp or tok in desc for tok in tokens):
            substring.append(entry)
    return exact or substring


def _load_candidate_entries(
    pool: ConnectionPool,
    month: str,
    *,
    start_date: date | None,
    end_date: date | None,
    currency: str,
    user_id: UUID,
) -> tuple[list[dict], str | None, list[dict]]:
    summarize_range_fn = _pkg_callable("summarize_range", summarize_range)
    summarize_fn = _pkg_callable("summarize", summarize)
    summarize_all_time_fn = _pkg_callable("summarize_all_time", summarize_all_time)
    if start_date is not None and end_date is not None:
        period_summary = summarize_range_fn(
            pool, start_date, end_date, currency=currency, user_id=user_id
        )
    else:
        period_summary = summarize_fn(pool, month, currency=currency, user_id=user_id)
    period_entries = list(period_summary.get("entries") or [])
    period_end = str(period_summary.get("end_date") or "") or None
    all_summary = summarize_all_time_fn(pool, currency=currency, user_id=user_id)
    all_entries = list(all_summary.get("entries") or [])
    return period_entries, period_end, all_entries


def _resolve_from_history(entries: list[dict], history: list[dict[str, str]] | None) -> list[dict]:
    if not history:
        return []
    last_assistant = next(
        (turn.get("content", "") for turn in reversed(history) if turn.get("role") == "assistant"),
        "",
    )
    if not last_assistant:
        return []
    low_msg = last_assistant.casefold()
    found: list[dict] = []
    seen: set[str] = set()
    for entry in entries:
        cp = str(entry.get("counterparty") or "").strip()
        eid = str(entry.get("id") or "")
        if cp and len(cp) >= 3 and cp.casefold() in low_msg and eid not in seen:
            found.append(entry)
            seen.add(eid)
    return found


def _disambiguate_entries_reply(verb: str, query: str, hits: list[dict]) -> dict[str, Any]:
    options: list[str] = []
    for entry in hits[:8]:
        cp = entry.get("counterparty") or entry.get("description") or "entry"
        amt = _format_money(entry.get("amount"), entry.get("currency"))
        issued = entry.get("issued_on") or "unknown date"
        ref = f", ref {entry['reference']}" if entry.get("reference") else ""
        options.append(f"{cp} ({amt}, {issued}{ref})")
    extra = f" (+{len(hits) - 8} more)" if len(hits) > 8 else ""
    return _action_reply(
        f'Multiple entries match "{query}" to {verb}: {"; ".join(options)}{extra}. '
        "Please specify the exact vendor name, date, or invoice reference.",
        [],
    )


def _load_subscriptions(
    pool: ConnectionPool,
    *,
    currency: str,
    user_id: UUID,
) -> list[dict[str, Any]]:
    list_subs_fn = _pkg_callable("list_subscriptions", list_subscriptions)
    try:
        payload = list_subs_fn(
            pool,
            currency=currency,
            user_id=user_id,
            materialize=False,
        )
    except AttributeError:
        return []
    if not isinstance(payload, dict):
        return []
    return [item for item in (payload.get("subscriptions") or []) if isinstance(item, dict)]


def _norm_sub_key(text: str) -> str:
    return re.sub(r"['’`]", "", text.casefold()).strip()


def _match_subscriptions_by_query(
    subscriptions: list[dict[str, Any]],
    needle: str,
    *,
    prefer_statuses: tuple[str, ...] = ("active", "paused", "cancelled"),
) -> list[dict[str, Any]]:
    low = _norm_sub_key(_clean_sub_target(needle))
    if not low:
        return []
    tokens = [tok for tok in re.split(r"\s+", low) if len(tok) >= 2]
    exact: list[dict[str, Any]] = []
    cp_sub: list[dict[str, Any]] = []
    desc_cat: list[dict[str, Any]] = []
    for sub in subscriptions:
        cp = _norm_sub_key(str(sub.get("counterparty") or ""))
        desc = _norm_sub_key(str(sub.get("description") or ""))
        cat = _norm_sub_key(str(sub.get("category") or ""))
        if low == cp:
            exact.append(sub)
        elif low in cp or (tokens and all(tok in cp for tok in tokens)):
            cp_sub.append(sub)
        elif (
            low in desc
            or (low == cat)
            or (tokens and all(tok in cp or tok in desc or tok in cat for tok in tokens))
        ):
            desc_cat.append(sub)

    rank_map = {st: idx for idx, st in enumerate(prefer_statuses)}
    candidates = exact or cp_sub or desc_cat
    return sorted(
        candidates,
        key=lambda item: (
            rank_map.get(str(item.get("status") or "").lower(), 99),
            str(item.get("counterparty") or "").lower(),
        ),
    )


def _resolve_subscription_from_history(
    subscriptions: list[dict[str, Any]],
    history: list[dict[str, str]] | None,
) -> list[dict[str, Any]]:
    if not history:
        return []
    last_assistant = next(
        (turn.get("content", "") for turn in reversed(history) if turn.get("role") == "assistant"),
        "",
    )
    if not last_assistant:
        return []
    low_msg = last_assistant.casefold()
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for sub in subscriptions:
        cp = str(sub.get("counterparty") or "").strip()
        sid = str(sub.get("id") or "")
        if cp and len(cp) >= 3 and cp.casefold() in low_msg and sid not in seen:
            found.append(sub)
            seen.add(sid)
    return found


def _disambiguate_subscriptions_reply(
    verb: str, query: str, hits: list[dict[str, Any]]
) -> dict[str, Any]:
    options: list[str] = []
    for sub in hits[:8]:
        cp = sub.get("counterparty") or "Subscription"
        amt = _format_money(sub.get("amount"), sub.get("currency"))
        cadence = sub.get("cadence_label") or str(sub.get("cadence_unit") or "recurring")
        status = str(sub.get("status") or "active")
        options.append(f"{cp} ({amt}, {cadence}, {status})")
    extra = f" (+{len(hits) - 8} more)" if len(hits) > 8 else ""
    return _action_reply(
        f'Multiple subscriptions match "{query}" to {verb}: {"; ".join(options)}{extra}. '
        "Please specify the exact subscription name.",
        [],
    )

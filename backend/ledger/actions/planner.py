"""Deterministic command planner and the resolver for the model's structured action plans."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from psycopg_pool import ConnectionPool

from ledger.actions.entry_actions import (
    _build_create_entry_reply,
    _build_entry_action,
    _resolve_entry_action,
)
from ledger.actions.matchers import (
    _BULK_ALL_OPEN_ANY_RE,
    _BULK_ALL_OPEN_BILLS_RE,
    _BULK_ALL_OPEN_RECEIVABLES_RE,
    _PRONOUN_SINGLE_RE,
    _clean_target_phrase,
    _disambiguate_entries_reply,
    _entry_is_open,
    _extract_recent_draft_from_history,
    _is_wildcard_destructive_target,
    _load_candidate_entries,
    _match_entries_by_query,
    _resolve_from_history,
    _split_targets,
)
from ledger.actions.parsers import (
    _AMOUNT_TOKEN_RE,
    _CREATE_ENTRY_RE,
    _DELETE_ENTRY_RE,
    _MARK_OPEN_RE,
    _MARK_PAID_RE,
    _READ_QUESTION_START_RE,
    _SET_BUDGET_RE,
    _SHORT_CAT_CORRECTION_RE,
    _UPDATE_AMOUNT_RE,
    _UPDATE_CATEGORY_RE,
    _default_year_from_month,
    _detect_unsupported_currency,
    _has_invalid_cadence_interval,
    _parse_money,
    _parse_target_date,
    _safe_iso_date,
    _strip_date_phrases,
    parse_subscription_command,
)
from ledger.actions.schemas import (
    _ISO_CURRENCIES,
    _SUBSCRIPTION_ACTION_TYPES,
    ActionPlanArgs,
    _action_reply,
    _format_money,
    _unsupported_currency_reply,
    normalize_action_plan_args,
)
from ledger.actions.subscription_actions import _resolve_subscription_action
from ledger.categorize import infer_category
from ledger.providers.fields import _clean_currency
from ledger.schemas import ProposedAction, ledger_today

Reply = dict[str, Any]
_CONFIRM = 'Click Confirm below or reply "yes"'
_INCOME_WORDS_RE = re.compile(
    r"\b(?:income|salary|freelance|revenue|received|payment\s+from|client"
    r"|refund|cashback|dividends?|rebate)\b",
    re.IGNORECASE,
)
_OPEN_WORDS_RE = re.compile(r"\b(?:unpaid|open|pending|due)\b", re.IGNORECASE)
_COUNTERPARTY_AFTER_PREPOSITION_RE = re.compile(
    r"\b(?:at|from|to|with)\s+([A-Za-z0-9][A-Za-z0-9 &'.-]{1,50}?)"
    r"(?=\s+(?:for|on|at|today|yesterday|\d{4}-\d{2}-\d{2})|$)",
    re.IGNORECASE,
)
_COUNTERPARTY_AFTER_FOR_RE = re.compile(
    r"\bfor\s+([A-Za-z][A-Za-z0-9 &'.-]{1,50}?)"
    r"(?=\s+(?:on|at|today|yesterday|\d{4}-\d{2}-\d{2})|$)",
    re.IGNORECASE,
)
_CREATE_FILLER_RE = re.compile(
    r"\b(?:record|recor|basically|actually|i\s+paid|i\s+spent|i\s+bought|i\s+received"
    r"|expense|income|entry|transaction|paid|unpaid|open|pending|for)\b",
    re.IGNORECASE,
)
_SUBSCRIPTION_WORD_RE = re.compile(r"\b(?:subscription|plan|membership|recurring)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Command:
    """A write command typed by the user, with what it is resolved against."""

    pool: ConnectionPool
    text: str
    month: str
    start_date: date | None
    end_date: date | None
    history: list[dict[str, str]] | None
    currency: str
    user_id: UUID

    def entries(self) -> tuple[list[dict], str | None, list[dict]]:
        """Return the selected period's entries, the period's last day, and every entry."""
        return _load_candidate_entries(
            self.pool,
            self.month,
            start_date=self.start_date,
            end_date=self.end_date,
            currency=self.currency,
            user_id=self.user_id,
        )


def _find_target(
    raw_target: str, history: list[dict[str, str]] | None, *pools: list[dict]
) -> list[dict]:
    """Entries a command names: the one the last reply mentioned for "it" or "that bill",
    else query matches in the first entry list that has any."""
    if _PRONOUN_SINGLE_RE.match(raw_target):
        return _resolve_from_history(pools[0], history)[:1]
    needle = _clean_target_phrase(raw_target)
    for entries in pools:
        if hits := _match_entries_by_query(entries, needle):
            return hits
    return []


def _resolve_currency(
    match: re.Match[str], default: str | None
) -> tuple[str | None, Reply | None]:
    """Read the currency a command writes next to its amount, or reply that it is unsupported."""
    if sym := match.group("sym"):
        return _clean_currency(sym) or default, None
    if code := match.group("code_before") or match.group("code_after"):
        upper = code.upper()
        if upper not in _ISO_CURRENCIES:
            return None, _unsupported_currency_reply(upper)
        return upper, None
    return default, None


def _mark_paid(match: re.Match[str], command: Command) -> Reply:
    raw_target = (match.group("target1") or match.group("target2") or "").strip()
    target_date = _parse_target_date(
        command.text, default_year=_default_year_from_month(command.month)
    )
    period_entries, period_end, all_entries = command.entries()
    open_period = [e for e in period_entries if _entry_is_open(e, period_end)]
    matched: list[dict] = []
    already_paid: list[dict] = []

    if _BULK_ALL_OPEN_BILLS_RE.match(raw_target):
        matched = [e for e in open_period if e.get("direction") == "expense"] or [
            e
            for e in _resolve_from_history(period_entries, command.history)
            if _entry_is_open(e, period_end)
        ]
    elif _BULK_ALL_OPEN_RECEIVABLES_RE.match(raw_target):
        matched = [e for e in open_period if e.get("direction") == "income"]
    elif _BULK_ALL_OPEN_ANY_RE.match(raw_target):
        matched = list(open_period)
    elif _PRONOUN_SINGLE_RE.match(raw_target):
        mentioned = _resolve_from_history(period_entries, command.history) or (
            _resolve_from_history(all_entries, command.history)
        )
        matched = [e for e in mentioned if _entry_is_open(e, period_end)][:1]
        if not matched:
            already_paid = mentioned[:1]
    else:
        seen_ids: set[str] = set()
        all_open = [e for e in all_entries if _entry_is_open(e)]
        for needle in _split_targets(raw_target):
            hits = _match_entries_by_query(open_period, needle) or _match_entries_by_query(
                all_open, needle
            )
            for item in hits[:3]:
                if str(item["id"]) not in seen_ids:
                    matched.append(item)
                    seen_ids.add(str(item["id"]))
            if not hits and (
                paid_hits := _match_entries_by_query(period_entries, needle)
                or _match_entries_by_query(all_entries, needle)
            ):
                already_paid.append(paid_hits[0])

    if not matched and already_paid:
        item = already_paid[0]
        name = item.get("counterparty") or item.get("description") or "That entry"
        amount = _format_money(item.get("amount"), item.get("currency"))
        paid_on = item.get("paid_on") or "already settled"
        return _action_reply(f"{name} ({amount}) is already marked as paid ({paid_on}).", [])
    if not matched:
        return _action_reply(
            f"I couldn't find an open entry matching \"{raw_target}\" to mark as paid.", []
        )

    actions = [
        _build_entry_action(
            item,
            action_type="mark_paid",
            label=f"Mark {item.get('counterparty') or 'entry'} as paid",
            change_summary=f"Status: Open -> Paid ({target_date.isoformat()})",
            status="paid",
            paid_on=target_date,
        )
        for item in matched[:10]
    ]
    if len(actions) == 1:
        one = actions[0]
        amount = _format_money(one["amount"], one["currency"])
        what = f"{one['counterparty'] or 'this entry'} ({amount}, issued {one['issued_on']})"
    else:
        names = ", ".join(a["counterparty"] or "entry" for a in actions)
        what = f"{len(actions)} open entries ({names})"
    return _action_reply(
        f"Ready to mark {what} as paid on {target_date.isoformat()}. "
        f"{_CONFIRM} to update your ledger.",
        actions,
    )


def _mark_open(match: re.Match[str], command: Command) -> Reply:
    raw_target = (match.group("target1") or match.group("target2") or "").strip()
    period_entries, period_end, all_entries = command.entries()
    paid_period = [e for e in period_entries if not _entry_is_open(e, period_end)]
    paid_ever = [e for e in all_entries if not _entry_is_open(e)]
    hits = _find_target(raw_target, command.history, paid_period, paid_ever)
    if not hits:
        if already_open := _find_target(
            raw_target, command.history, period_entries, all_entries
        ):
            item = already_open[0]
            name = item.get("counterparty") or item.get("description") or "That entry"
            amount = _format_money(item.get("amount"), item.get("currency"))
            return _action_reply(f"{name} ({amount}) is already marked as open (unpaid).", [])
        return _action_reply(
            f"I couldn't find a paid entry matching \"{raw_target}\" to reopen.", []
        )
    if len(hits) > 1:
        return _disambiguate_entries_reply("reopen", raw_target, hits)
    item = hits[0]
    name = item.get("counterparty") or "entry"
    action = _build_entry_action(
        item,
        action_type="mark_open",
        label=f"Mark {name} as open",
        change_summary="Status: Paid -> Open (unpaid)",
        status="open",
        clear_paid_on=True,
    )
    amount = _format_money(item.get("amount"), item.get("currency"))
    return _action_reply(
        f"Ready to reopen {name} ({amount}) as unpaid. {_CONFIRM} to update your ledger.",
        [action],
    )


def _set_budget(match: re.Match[str], command: Command) -> Reply | None:
    raw_category = (match.group("cat1") or match.group("cat2") or "").strip()
    limit = _parse_money(match.group("amt") or "")
    if not raw_category or limit is None:
        return None
    category = (
        infer_category(None, raw_category, "expense", existing=raw_category)
        or raw_category.lower()
    )
    currency, unsupported = _resolve_currency(match, command.currency.strip().upper())
    if unsupported is not None:
        return unsupported
    if currency is None or currency not in _ISO_CURRENCIES:
        return _unsupported_currency_reply(str(currency))
    shown = _format_money(limit, currency)
    action = ProposedAction(
        action_type="set_budget",
        label=f"Set {category.title()} budget to {shown}",
        change_summary=f"Monthly limit -> {shown}",
        category=category,
        monthly_limit=limit,
        currency=currency,
    ).model_dump(mode="json")
    return _action_reply(
        f"Ready to set your monthly {category} budget to {shown}. {_CONFIRM} to save.",
        [action],
    )


def _subscription_command(command: Command) -> Reply | None:
    """Create, update, pause, resume, cancel or delete a subscription the text names.

    A bare price edit ("update Acme to $50") is a subscription command only when a matching
    subscription exists; otherwise the entry commands get to read it.
    """
    parsed = parse_subscription_command(
        command.text, month=command.month, default_currency=command.currency
    )
    if parsed is None:
        return None
    plan = ActionPlanArgs.model_validate(normalize_action_plan_args(parsed))
    reply = _resolve_subscription_action(
        command.pool,
        plan,
        command.month,
        history=command.history,
        currency=command.currency,
        user_id=command.user_id,
    )
    bare_price_edit = (
        plan.action_type == "update_subscription"
        and plan.cadence_unit is None
        and plan.billing_day is None
        and plan.billing_month is None
        and not _SUBSCRIPTION_WORD_RE.search(command.text)
    )
    return reply if reply.get("proposed_actions") or not bare_price_edit else None


def _update_category(match: re.Match[str], command: Command) -> Reply:
    raw_target = (match.group("target1") or match.group("target2") or "").strip()
    raw_category = (match.group("cat1") or match.group("cat2") or "").strip()
    period_entries, _, all_entries = command.entries()
    hits = _find_target(raw_target, command.history, period_entries, all_entries)
    if not hits:
        return _action_reply(
            f"I couldn't find an entry matching \"{raw_target}\" to recategorize.", []
        )
    if len(hits) > 1:
        return _disambiguate_entries_reply("update", raw_target, hits)
    item = hits[0]
    name = item.get("counterparty") or "entry"
    new_category = (
        infer_category(None, raw_category, item.get("direction"), existing=raw_category)
        or raw_category.lower()
    )
    old_category = item.get("category") or "uncategorized"
    action = _build_entry_action(
        item,
        action_type="update_entry",
        label=f"Update {name} category",
        change_summary=f"Category: {old_category} -> {new_category}",
        category=new_category,
    )
    return _action_reply(
        f"Ready to change {name}'s category from {old_category} to {new_category}. "
        f"{_CONFIRM} to apply.",
        [action],
    )


def _update_amount(match: re.Match[str], command: Command) -> Reply | None:
    raw_target = (match.group("target") or "").strip()
    new_amount = _parse_money(match.group("amt") or "")
    if new_amount is None:
        return None
    explicit_currency, unsupported = _resolve_currency(match, None)
    if unsupported is not None:
        return unsupported
    period_entries, _, all_entries = command.entries()
    hits = _find_target(raw_target, command.history, period_entries, all_entries)
    if not hits:
        return _action_reply(f"I couldn't find an entry matching \"{raw_target}\" to update.", [])
    if len(hits) > 1:
        return _disambiguate_entries_reply("update", raw_target, hits)
    item = hits[0]
    name = item.get("counterparty") or "entry"
    old_currency = str(item.get("currency") or command.currency).upper()
    old_shown = _format_money(item.get("amount"), old_currency)
    new_shown = _format_money(new_amount, explicit_currency or old_currency)
    action = _build_entry_action(
        item,
        action_type="update_entry",
        label=f"Update {name} amount",
        change_summary=f"Amount: {old_shown} -> {new_shown}",
        amount=new_amount,
        currency=explicit_currency,
    )
    return _action_reply(
        f"Ready to update {name} from {old_shown} to {new_shown}. {_CONFIRM} to save.",
        [action],
    )


def _delete_entry(match: re.Match[str], command: Command) -> Reply:
    raw_target = (match.group("target") or "").strip()
    if _is_wildcard_destructive_target(raw_target, _clean_target_phrase(raw_target)):
        return _action_reply(
            "Bulk deletion of all entries is not supported. Please specify the exact vendor name, "
            "date, or invoice reference of the entry you want to delete.",
            [],
        )
    period_entries, _, all_entries = command.entries()
    if _PRONOUN_SINGLE_RE.match(raw_target):
        hits = _resolve_from_history(period_entries, command.history)
    else:
        hits = _find_target(raw_target, command.history, period_entries, all_entries)
    if not hits:
        return _action_reply(f"I couldn't find an entry matching \"{raw_target}\" to delete.", [])
    if len(hits) > 1:
        return _disambiguate_entries_reply("delete", raw_target, hits)
    item = hits[0]
    name = item.get("counterparty") or "entry"
    amount = _format_money(item.get("amount"), item.get("currency"))
    action = _build_entry_action(
        item,
        action_type="delete_entry",
        label=f"Delete {name}",
        change_summary=f"Remove {name} ({amount}) from your ledger",
    )
    return _action_reply(
        f"Ready to delete {name} ({amount}, issued {item.get('issued_on')}). "
        f"{_CONFIRM} to remove it from your ledger.",
        [action],
    )


def _create_entry(match: re.Match[str], command: Command) -> Reply | None:
    body = match.group("body").strip()
    amount_match = _AMOUNT_TOKEN_RE.search(body)
    if not amount_match:
        if unsupported := _detect_unsupported_currency(body):
            return _unsupported_currency_reply(unsupported)
        return None
    raw_amount = (
        amount_match.group("amt1") or amount_match.group("amt2") or amount_match.group("amt3")
    )
    amount = _parse_money(raw_amount or "")
    if amount is None:
        return None
    currency, unsupported = _resolve_currency(amount_match, command.currency.strip().upper())
    if unsupported is not None:
        return unsupported
    if currency is None or currency not in _ISO_CURRENCIES:
        return _unsupported_currency_reply(str(currency))

    direction = "income" if _INCOME_WORDS_RE.search(body) else "expense"
    status = "open" if _OPEN_WORDS_RE.search(body) else "paid"
    entry_date = _parse_target_date(body, default_year=_default_year_from_month(command.month))

    body_without_dates = _strip_date_phrases(body)
    name_match = _COUNTERPARTY_AFTER_PREPOSITION_RE.search(
        body_without_dates
    ) or _COUNTERPARTY_AFTER_FOR_RE.search(body_without_dates)
    counterparty = name_match.group(1).strip(" ,.;:") if name_match else None
    if counterparty and counterparty == counterparty.lower():
        counterparty = counterparty.title()

    remainder = _strip_date_phrases(
        body[: amount_match.start()] + " " + body[amount_match.end() :]
    )
    remainder = re.sub(r"^[,.;:\s]+|[,.;:\s]+$", "", _CREATE_FILLER_RE.sub(" ", remainder))
    description = " ".join(remainder.split()).strip() or (counterparty or "Manual entry")
    counterparty = counterparty or description[:80]
    category = infer_category(counterparty, description, direction) or (
        "income" if direction == "income" else "other"
    )
    return _build_create_entry_reply(
        counterparty=counterparty,
        amount=amount,
        currency=currency,
        category=category,
        direction=direction,
        status=status,
        issued_on=entry_date,
        paid_on=entry_date if status == "paid" else None,
        description=description,
    )


def _category_correction(command: Command) -> Reply | None:
    """Apply a short follow-up ("no, it's fuel") to the create_entry draft just proposed."""
    draft = _extract_recent_draft_from_history(command.history)
    match = _SHORT_CAT_CORRECTION_RE.match(command.text)
    if not draft or match is None:
        return None
    direction = draft.get("direction") or "expense"
    raw_category = match.group("cat").strip()
    category = infer_category(None, raw_category, direction, existing=raw_category)
    amount = _parse_money(draft.get("amount") or "")
    if not category or amount is None:
        return None
    year = _default_year_from_month(command.month)
    issued_on = _safe_iso_date(draft.get("issued_on"), default_year=year) or ledger_today()
    status = draft.get("status") or "paid"
    paid_on = (
        None
        if status == "open"
        else _safe_iso_date(draft.get("paid_on"), default_year=year) or issued_on
    )
    counterparty = draft.get("counterparty") or "Manual entry"
    return _build_create_entry_reply(
        counterparty=counterparty,
        amount=amount,
        currency=(draft.get("currency") or command.currency).upper(),
        category=category,
        direction=direction,
        status=status,
        issued_on=issued_on,
        paid_on=paid_on,
        description=draft.get("description") or counterparty,
    )


CommandHandler = Callable[[re.Match[str], Command], Reply | None]

# Checked in order; the first pattern that matches the whole text decides the reply.
_STATUS_AND_BUDGET_COMMANDS: tuple[tuple[re.Pattern[str], CommandHandler], ...] = (
    (_MARK_PAID_RE, _mark_paid),
    (_MARK_OPEN_RE, _mark_open),
    (_SET_BUDGET_RE, _set_budget),
)
_ENTRY_COMMANDS: tuple[tuple[re.Pattern[str], CommandHandler], ...] = (
    (_UPDATE_CATEGORY_RE, _update_category),
    (_UPDATE_AMOUNT_RE, _update_amount),
    (_DELETE_ENTRY_RE, _delete_entry),
    (_CREATE_ENTRY_RE, _create_entry),
)


def plan_proposed_action(
    pool: ConnectionPool,
    question: str,
    month: str,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    history: list[dict[str, str]] | None = None,
    currency: str = "USD",
    user_id: UUID,
) -> Reply | None:
    """Return a ready-to-confirm Answer payload if ``question`` is a ledger write command.

    Commands are read in a fixed order: status changes and budgets, then subscription
    commands, then entry edits and new entries, then a short correction to the last draft.
    """
    text = re.sub(r"\s+", " ", question).strip()
    if not text or "?" in text or _READ_QUESTION_START_RE.match(text):
        return None
    if _has_invalid_cadence_interval(text):
        return _action_reply("Billing interval must be a whole number between 1 and 366.", [])
    command = Command(pool, text, month, start_date, end_date, history, currency, user_id)
    for pattern, handler in _STATUS_AND_BUDGET_COMMANDS:
        if match := pattern.match(text):
            return handler(match, command)
    if (reply := _subscription_command(command)) is not None:
        return reply
    for pattern, handler in _ENTRY_COMMANDS:
        if match := pattern.match(text):
            return handler(match, command)
    return _category_correction(command)


def resolve_action_plan(
    pool: ConnectionPool,
    plan: ActionPlanArgs,
    month: str,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    history: list[dict[str, str]] | None = None,
    currency: str = "USD",
    user_id: UUID,
) -> Reply:
    """Resolve the model's ``propose_ledger_action`` call against the user's real entries."""
    if plan.action_type in _SUBSCRIPTION_ACTION_TYPES:
        return _resolve_subscription_action(
            pool, plan, month, history=history, currency=currency, user_id=user_id
        )
    return _resolve_entry_action(
        pool,
        plan,
        month,
        start_date=start_date,
        end_date=end_date,
        history=history,
        currency=currency,
        user_id=user_id,
    )

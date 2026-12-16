"""Entry and budget action builders, draft merging, and structured resolvers."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from psycopg_pool import ConnectionPool

from ledger.actions.matchers import (
    _BULK_ALL_OPEN_ANY_RE,
    _BULK_ALL_OPEN_BILLS_RE,
    _BULK_ALL_OPEN_RECEIVABLES_RE,
    _PRONOUN_SINGLE_RE,
    _clean_target_phrase,
    _counterparties_match,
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
    _default_year_from_month,
    _parse_money,
    _safe_iso_date,
)
from ledger.actions.schemas import (
    _ISO_CURRENCIES,
    ActionPlanArgs,
    _action_reply,
    _format_money,
    _unsupported_currency_reply,
)
from ledger.auth import DEMO_USER_ID
from ledger.categorize import infer_category
from ledger.schemas import ProposedAction, ledger_today


def _build_entry_action(
    entry: dict,
    *,
    action_type: str,
    label: str,
    change_summary: str,
    counterparty: str | None = None,
    reference: str | None = None,
    description: str | None = None,
    direction: str | None = None,
    status: str | None = None,
    issued_on: date | None = None,
    paid_on: date | None = None,
    clear_paid_on: bool = False,
    category: str | None = None,
    amount: Decimal | None = None,
    currency: str | None = None,
) -> dict[str, Any]:
    resolved_status = (status or str(entry.get("status") or "paid")).lower()
    resolved_paid_on: date | None
    if clear_paid_on or resolved_status == "open":
        resolved_paid_on = None
    elif paid_on is not None:
        resolved_paid_on = paid_on
    elif entry.get("paid_on"):
        resolved_paid_on = date.fromisoformat(str(entry["paid_on"]))
    else:
        resolved_paid_on = None

    resolved_issued_on = (
        issued_on
        if issued_on is not None
        else (
            date.fromisoformat(str(entry["issued_on"])) if entry.get("issued_on") else ledger_today()
        )
    )
    resolved_amount = amount if amount is not None else Decimal(str(entry["amount"]))
    resolved_currency = (currency or str(entry.get("currency") or "USD")).upper()
    same_money = amount is None and currency is None
    base_amt = (
        Decimal(str(entry["base_amount"]))
        if entry.get("base_amount") is not None and same_money
        else None
    )

    return ProposedAction(
        action_type=action_type,  # type: ignore[arg-type]
        label=label,
        change_summary=change_summary,
        entry_id=UUID(str(entry["id"])),
        document_id=UUID(str(entry["document_id"])) if entry.get("document_id") else None,
        counterparty=counterparty if counterparty is not None else entry.get("counterparty"),
        reference=reference if reference is not None else entry.get("reference"),
        amount=resolved_amount.quantize(Decimal("0.01")),
        currency=resolved_currency,
        base_amount=base_amt.quantize(Decimal("0.01")) if base_amt is not None else None,
        base_currency=str(entry.get("base_currency")).upper()
        if entry.get("base_currency") and same_money
        else None,
        category=category if category is not None else entry.get("category"),
        direction=(direction or entry.get("direction")),  # type: ignore[arg-type]
        status=resolved_status,  # type: ignore[arg-type]
        issued_on=resolved_issued_on,
        paid_on=resolved_paid_on,
        description=description if description is not None else entry.get("description"),
        evidence=entry.get("evidence"),
    ).model_dump(mode="json")


def _build_create_entry_reply(
    *,
    counterparty: str,
    amount: Decimal,
    currency: str,
    category: str,
    direction: str,
    status: str,
    issued_on: date,
    paid_on: date | None,
    description: str,
    reference: str | None = None,
) -> dict[str, Any]:
    amt_str = _format_money(amount, currency)
    act = ProposedAction(
        action_type="create_entry",
        label=f"Add {counterparty} ({amt_str})",
        change_summary=f"New {status} {direction} · {category} · {issued_on.isoformat()}",
        counterparty=counterparty,
        reference=reference,
        amount=amount,
        currency=currency,
        category=category,
        direction=direction,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        issued_on=issued_on,
        paid_on=paid_on,
        description=description,
    ).model_dump(mode="json")
    return _action_reply(
        f"Ready to add a {status} {direction} for {counterparty} ({amt_str}, {category}, "
        f"{issued_on.isoformat()}). Click Confirm below or reply \"yes\" to save it to your ledger.",
        [act],
    )


def _merge_unsaved_create_draft(
    plan: ActionPlanArgs,
    draft: dict[str, str],
    *,
    month: str,
    default_currency: str,
) -> dict[str, Any] | None:
    """Merge partial/follow-up LLM edits onto a recently proposed unsaved create_entry draft."""
    year_hint = _default_year_from_month(month)
    parsed_amt = _parse_money(plan.amount or draft.get("amount") or "")
    if parsed_amt is None:
        return None
    resolved_curr = (plan.currency or draft.get("currency") or default_currency).strip().upper()
    if resolved_curr not in _ISO_CURRENCIES:
        return _unsupported_currency_reply(resolved_curr)
    direction = plan.direction or draft.get("direction") or "expense"
    status = plan.status or draft.get("status") or "paid"
    issued = (
        _safe_iso_date(plan.issued_on, default_year=year_hint)
        or _safe_iso_date(draft.get("issued_on"), default_year=year_hint)
        or _safe_iso_date(plan.paid_on, default_year=year_hint)
        or ledger_today()
    )
    paid = (
        None
        if status == "open"
        else (
            _safe_iso_date(plan.paid_on, default_year=year_hint)
            or _safe_iso_date(draft.get("paid_on"), default_year=year_hint)
            or issued
        )
    )
    cp = (plan.counterparty or draft.get("counterparty") or plan.description or "Manual entry").strip()
    desc = (plan.description or draft.get("description") or cp).strip()
    raw_cat = plan.category or draft.get("category")
    cat = infer_category(cp, desc, direction, existing=raw_cat) or (
        "income" if direction == "income" else "other"
    )
    return _build_create_entry_reply(
        counterparty=cp,
        amount=parsed_amt,
        currency=resolved_curr,
        category=cat,
        direction=direction,
        status=status,
        issued_on=issued,
        paid_on=paid,
        description=desc,
        reference=plan.reference,
    )


def _resolve_set_budget(
    plan: ActionPlanArgs,
    *,
    target_raw: str,
    currency: str,
) -> dict[str, Any]:
    target_curr = (plan.currency or currency).strip().upper()
    if target_curr not in _ISO_CURRENCIES:
        return _unsupported_currency_reply(target_curr)
    raw_cat = (plan.category or target_raw).strip()
    limit_val = _parse_money(plan.monthly_limit or plan.amount or "")
    if not raw_cat or limit_val is None:
        return _action_reply(
            "Tell me which category and monthly dollar limit you'd like to set (for example: "
            "\"Set groceries budget to $400\").",
            [],
        )
    resolved_cat = infer_category(None, raw_cat, "expense", existing=raw_cat) or raw_cat.lower()
    act = ProposedAction(
        action_type="set_budget",
        label=f"Set {resolved_cat.title()} budget to {_format_money(limit_val, target_curr)}",
        change_summary=f"Monthly limit -> {_format_money(limit_val, target_curr)}",
        category=resolved_cat,
        monthly_limit=limit_val,
        currency=target_curr,
    ).model_dump(mode="json")
    return _action_reply(
        f"Ready to set your monthly {resolved_cat} budget to {_format_money(limit_val, target_curr)}. "
        "Click Confirm below or reply \"yes\" to save.",
        [act],
    )


def _resolve_create_entry(
    plan: ActionPlanArgs,
    *,
    target_raw: str,
    month: str,
    year_hint: int,
    history: list[dict[str, str]] | None,
    currency: str,
) -> dict[str, Any]:
    if plan.currency and plan.currency.strip().upper() not in _ISO_CURRENCIES:
        return _unsupported_currency_reply(plan.currency)
    recent_draft = _extract_recent_draft_from_history(history)
    if recent_draft and (not plan.amount or not plan.counterparty):
        draft_state = recent_draft.get("_state", "pending")
        same_or_missing_cp = (
            plan.counterparty is None
            or _counterparties_match(plan.counterparty, recent_draft.get("counterparty"))
        )
        should_merge = same_or_missing_cp or (
            draft_state == "pending" and plan.amount is None
        )
        if should_merge:
            merged = _merge_unsaved_create_draft(
                plan, recent_draft, month=month, default_currency=currency
            )
            if merged is not None:
                return merged
    parsed_amt = _parse_money(plan.amount or "")
    if parsed_amt is None:
        return _action_reply(
            "Please include the amount for the entry you want to add (for example: "
            "\"Add $18.50 coffee expense at Blue Bottle\").",
            [],
        )
    resolved_curr = (plan.currency or currency).strip().upper()
    if resolved_curr not in _ISO_CURRENCIES:
        return _unsupported_currency_reply(resolved_curr)
    direction = plan.direction or "expense"
    status = plan.status or "paid"
    issued = (
        _safe_iso_date(plan.issued_on, default_year=year_hint)
        or _safe_iso_date(plan.paid_on, default_year=year_hint)
        or ledger_today()
    )
    paid = (
        None
        if status == "open"
        else (_safe_iso_date(plan.paid_on, default_year=year_hint) or issued)
    )
    cp = (plan.counterparty or target_raw or plan.description or "Manual entry").strip()
    desc = (plan.description or cp).strip()
    cat = infer_category(cp, desc, direction, existing=plan.category) or (
        "income" if direction == "income" else "other"
    )
    return _build_create_entry_reply(
        counterparty=cp,
        amount=parsed_amt,
        currency=resolved_curr,
        category=cat,
        direction=direction,
        status=status,
        issued_on=issued,
        paid_on=paid,
        description=desc,
        reference=plan.reference,
    )


def _resolve_mark_paid(
    plan: ActionPlanArgs,
    *,
    target_raw: str,
    year_hint: int,
    period_entries: list[dict],
    period_end: str | None,
    all_entries: list[dict],
    history: list[dict[str, str]] | None,
) -> dict[str, Any]:
    open_period = [e for e in period_entries if _entry_is_open(e, period_end)]
    target_date = _safe_iso_date(plan.paid_on, default_year=year_hint) or ledger_today()
    matched: list[dict] = []
    if _BULK_ALL_OPEN_BILLS_RE.match(target_raw):
        matched = [e for e in open_period if e.get("direction") == "expense"]
    elif _BULK_ALL_OPEN_RECEIVABLES_RE.match(target_raw):
        matched = [e for e in open_period if e.get("direction") == "income"]
    elif _BULK_ALL_OPEN_ANY_RE.match(target_raw):
        matched = list(open_period)
    elif not target_raw or _PRONOUN_SINGLE_RE.match(target_raw):
        matched = [
            e for e in _resolve_from_history(period_entries, history)
            if _entry_is_open(e, period_end)
        ][:1]
    else:
        seen_ids: set[str] = set()
        for needle in _split_targets(target_raw):
            hits = _match_entries_by_query(open_period, needle) or _match_entries_by_query(
                [e for e in all_entries if _entry_is_open(e)], needle
            )
            for item in hits[:3]:
                eid = str(item["id"])
                if eid not in seen_ids:
                    matched.append(item)
                    seen_ids.add(eid)
    if not matched:
        paid_hits = _match_entries_by_query(period_entries, _clean_target_phrase(target_raw)) or (
            _match_entries_by_query(all_entries, _clean_target_phrase(target_raw))
        )
        if paid_hits:
            item = paid_hits[0]
            return _action_reply(
                f"{item.get('counterparty') or 'That entry'} "
                f"({_format_money(item.get('amount'), item.get('currency'))}) is already marked as paid "
                f"({item.get('paid_on') or 'settled'}).",
                [],
            )
        return _action_reply(
            f"I couldn't find an open entry matching \"{target_raw or 'that item'}\" to mark as paid.",
            [],
        )
    built = [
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
    if len(built) == 1:
        one = built[0]
        return _action_reply(
            f"Ready to mark {one['counterparty']} ({_format_money(one['amount'], one['currency'])}) "
            f"as paid on {target_date.isoformat()}. Click Confirm below or reply \"yes\" to update your ledger.",
            built,
        )
    names = ", ".join(a["counterparty"] or "entry" for a in built)
    return _action_reply(
        f"Ready to mark {len(built)} open entries ({names}) as paid on {target_date.isoformat()}. "
        "Click Confirm below or reply \"yes\" to update your ledger.",
        built,
    )


def _resolve_update_entry_fields(
    plan: ActionPlanArgs,
    *,
    item: dict,
    cp: str,
    year_hint: int,
) -> dict[str, Any]:
    changes: list[str] = []
    new_cp = (
        plan.counterparty
        if plan.counterparty and plan.counterparty.casefold() != str(item.get("counterparty") or "").casefold()
        else None
    )
    if new_cp:
        changes.append(f"Vendor: {cp} -> {new_cp}")

    new_ref = (
        plan.reference
        if plan.reference and plan.reference != item.get("reference")
        else None
    )
    if new_ref:
        changes.append(f"Ref: {item.get('reference') or 'none'} -> {new_ref}")

    new_desc = (
        plan.description
        if plan.description and plan.description != item.get("description")
        else None
    )
    if new_desc:
        changes.append(f"Description -> {new_desc}")

    new_cat: str | None = None
    if plan.category:
        resolved_cat = (
            infer_category(
                None, plan.category, plan.direction or item.get("direction"), existing=plan.category
            )
            or plan.category.lower()
        )
        if resolved_cat != str(item.get("category") or "").lower():
            new_cat = resolved_cat
            changes.append(f"Category: {item.get('category') or 'none'} -> {new_cat}")

    new_amt = _parse_money(plan.amount or "") if plan.amount else None
    new_curr = plan.currency.upper() if plan.currency else None
    if new_amt is not None or (new_curr and new_curr != str(item.get("currency") or "").upper()):
        old_money = _format_money(item.get("amount"), item.get("currency"))
        next_money = _format_money(
            new_amt if new_amt is not None else item.get("amount"),
            new_curr or item.get("currency"),
        )
        changes.append(f"Amount: {old_money} -> {next_money}")

    new_dir = plan.direction if plan.direction and plan.direction != item.get("direction") else None
    if new_dir:
        changes.append(f"Direction: {item.get('direction')} -> {new_dir}")

    new_issued = _safe_iso_date(plan.issued_on, default_year=year_hint)
    if new_issued and new_issued.isoformat() != str(item.get("issued_on") or ""):
        changes.append(f"Issued: {item.get('issued_on')} -> {new_issued.isoformat()}")

    new_status = plan.status if plan.status and plan.status != item.get("status") else None
    new_paid = _safe_iso_date(plan.paid_on, default_year=year_hint)
    effective_status = (new_status or str(item.get("status") or "paid")).lower()
    if effective_status == "open":
        clear_paid = True
        new_paid = None
    else:
        clear_paid = False
        if new_status == "paid" and new_paid is None:
            new_paid = ledger_today()
    if new_status:
        changes.append(f"Status: {item.get('status')} -> {new_status}")
    if new_paid and new_paid.isoformat() != str(item.get("paid_on") or ""):
        changes.append(f"Paid date -> {new_paid.isoformat()}")

    if not changes:
        return _action_reply(
            f"I found {cp} ({_format_money(item.get('amount'), item.get('currency'))}), "
            "but didn't see any fields to change. Tell me which field to update (amount, category, "
            "description, vendor, reference, status, or date).",
            [],
        )

    summary_line = " · ".join(changes)
    act = _build_entry_action(
        item,
        action_type="update_entry",
        label=f"Edit {cp}",
        change_summary=summary_line,
        counterparty=new_cp,
        reference=new_ref,
        description=new_desc,
        direction=new_dir,
        status=new_status,
        issued_on=new_issued,
        paid_on=new_paid,
        clear_paid_on=clear_paid,
        category=new_cat,
        amount=new_amt,
        currency=new_curr,
    )
    return _action_reply(
        f"Ready to update {cp} ({summary_line.replace('->', 'to')}). "
        "Click Confirm below or reply \"yes\" to save the edit to your ledger and document record.",
        [act],
    )


def _resolve_entry_action(
    pool: ConnectionPool,
    plan: ActionPlanArgs,
    month: str,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    history: list[dict[str, str]] | None = None,
    currency: str = "USD",
    user_id: UUID = DEMO_USER_ID,
) -> dict[str, Any]:
    """Resolve an entry or budget `ActionPlanArgs` against real PostgreSQL entries."""
    action_type = plan.action_type
    target_raw = (plan.target_query or plan.counterparty or "").strip()
    year_hint = _default_year_from_month(month)

    if action_type == "set_budget":
        return _resolve_set_budget(plan, target_raw=target_raw, currency=currency)

    if action_type == "create_entry":
        return _resolve_create_entry(
            plan,
            target_raw=target_raw,
            month=month,
            year_hint=year_hint,
            history=history,
            currency=currency,
        )

    period_entries, period_end, all_entries = _load_candidate_entries(
        pool,
        month,
        start_date=start_date,
        end_date=end_date,
        currency=currency,
        user_id=user_id,
    )

    if action_type == "mark_paid":
        return _resolve_mark_paid(
            plan,
            target_raw=target_raw,
            year_hint=year_hint,
            period_entries=period_entries,
            period_end=period_end,
            all_entries=all_entries,
            history=history,
        )

    # Single-entry lookup for mark_open / update_entry / delete_entry
    needle = _clean_target_phrase(target_raw)
    if action_type == "delete_entry" and _is_wildcard_destructive_target(target_raw, needle):
        return _action_reply(
            "Bulk deletion of all entries is not supported. Please specify the exact vendor name, "
            "date, or invoice reference of the entry you want to delete.",
            [],
        )
    if action_type == "update_entry" and plan.currency:
        cand_curr = plan.currency.strip().upper()
        if cand_curr not in _ISO_CURRENCIES:
            return _unsupported_currency_reply(cand_curr)
    recent_draft = _extract_recent_draft_from_history(history)
    if (
        action_type == "update_entry"
        and recent_draft is not None
        and (
            not needle
            or bool(_PRONOUN_SINGLE_RE.match(target_raw))
            or _counterparties_match(needle, recent_draft.get("counterparty"))
        )
    ):
        merged = _merge_unsaved_create_draft(
            plan, recent_draft, month=month, default_currency=currency
        )
        if merged is not None:
            return merged

    if not needle or _PRONOUN_SINGLE_RE.match(target_raw):
        hits = _resolve_from_history(period_entries, history) or _resolve_from_history(
            all_entries, history
        )
    else:
        hits = _match_entries_by_query(period_entries, needle) or _match_entries_by_query(
            all_entries, needle
        )

    if not hits:
        return _action_reply(
            f"I couldn't find an entry matching \"{target_raw or 'that document'}\" in your ledger.",
            [],
        )

    item = hits[0]
    cp = item.get("counterparty") or item.get("description") or "entry"

    if action_type == "mark_open":
        paid_hits = [h for h in hits if not _entry_is_open(h, period_end)]
        if not paid_hits:
            return _action_reply(
                f"{cp} ({_format_money(item.get('amount'), item.get('currency'))}) "
                "is already marked as open (unpaid).",
                [],
            )
        if len(paid_hits) > 1:
            return _disambiguate_entries_reply("reopen", target_raw or "that entry", paid_hits)
        item = paid_hits[0]
        cp = item.get("counterparty") or item.get("description") or "entry"
        act = _build_entry_action(
            item,
            action_type="mark_open",
            label=f"Mark {cp} as open",
            change_summary="Status: Paid -> Open (unpaid)",
            status="open",
            clear_paid_on=True,
        )
        return _action_reply(
            f"Ready to reopen {cp} ({_format_money(item.get('amount'), item.get('currency'))}) as unpaid. "
            "Click Confirm below or reply \"yes\" to apply.",
            [act],
        )

    if action_type == "delete_entry":
        if len(hits) > 1:
            return _disambiguate_entries_reply("delete", target_raw or "that entry", hits)
        amt_str = _format_money(item.get("amount"), item.get("currency"))
        act = _build_entry_action(
            item,
            action_type="delete_entry",
            label=f"Delete {cp}",
            change_summary=f"Remove {cp} ({amt_str}) from your ledger",
        )
        return _action_reply(
            f"Ready to delete {cp} ({amt_str}, issued {item.get('issued_on')}). "
            "Click Confirm below or reply \"yes\" to remove it.",
            [act],
        )

    if len(hits) > 1:
        return _disambiguate_entries_reply("update", target_raw or "that entry", hits)
    return _resolve_update_entry_fields(plan, item=item, cp=cp, year_hint=year_hint)

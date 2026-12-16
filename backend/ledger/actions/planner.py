"""Top-level deterministic action planner and structured LLM action-plan resolver."""

from __future__ import annotations

import re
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
from ledger.auth import DEMO_USER_ID
from ledger.categorize import infer_category
from ledger.providers.fields import _clean_currency
from ledger.schemas import ProposedAction, ledger_today


def plan_proposed_action(
    pool: ConnectionPool,
    question: str,
    month: str,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    history: list[dict[str, str]] | None = None,
    currency: str = "USD",
    user_id: UUID = DEMO_USER_ID,
) -> dict[str, Any] | None:
    """Return a ready-to-confirm Answer payload if `question` requests a ledger write action."""
    text = re.sub(r"\s+", " ", question).strip()
    if not text or "?" in text or _READ_QUESTION_START_RE.match(text):
        return None
    if _has_invalid_cadence_interval(text):
        return _action_reply(
            "Billing interval must be a whole number between 1 and 366.",
            [],
        )

    # 1. Mark paid / settle
    if match := _MARK_PAID_RE.match(text):
        raw_target = (match.group("target1") or match.group("target2") or "").strip()
        target_date = _parse_target_date(text, default_year=_default_year_from_month(month))
        period_entries, period_end, all_entries = _load_candidate_entries(
            pool,
            month,
            start_date=start_date,
            end_date=end_date,
            currency=currency,
            user_id=user_id,
        )
        open_period = [e for e in period_entries if _entry_is_open(e, period_end)]

        matched: list[dict] = []
        already_paid: list[dict] = []

        if _BULK_ALL_OPEN_BILLS_RE.match(raw_target):
            matched = [e for e in open_period if e.get("direction") == "expense"]
            if not matched:
                hist_open = [
                    e for e in _resolve_from_history(period_entries, history)
                    if _entry_is_open(e, period_end)
                ]
                matched = hist_open
        elif _BULK_ALL_OPEN_RECEIVABLES_RE.match(raw_target):
            matched = [e for e in open_period if e.get("direction") == "income"]
        elif _BULK_ALL_OPEN_ANY_RE.match(raw_target):
            matched = list(open_period)
        elif _PRONOUN_SINGLE_RE.match(raw_target):
            hist = _resolve_from_history(period_entries, history) or _resolve_from_history(
                all_entries, history
            )
            matched = [e for e in hist if _entry_is_open(e, period_end)][:1]
            if not matched and hist:
                already_paid = hist[:1]
        else:
            seen_ids: set[str] = set()
            for needle in _split_targets(raw_target):
                hits = _match_entries_by_query(open_period, needle)
                if not hits:
                    all_open = [e for e in all_entries if _entry_is_open(e)]
                    hits = _match_entries_by_query(all_open, needle)
                if hits:
                    for item in hits[:3]:
                        eid = str(item["id"])
                        if eid not in seen_ids:
                            matched.append(item)
                            seen_ids.add(eid)
                else:
                    paid_hits = _match_entries_by_query(period_entries, needle) or (
                        _match_entries_by_query(all_entries, needle)
                    )
                    if paid_hits:
                        already_paid.append(paid_hits[0])

        if not matched and already_paid:
            item = already_paid[0]
            cp = item.get("counterparty") or item.get("description") or "That entry"
            amt = _format_money(item.get("amount"), item.get("currency"))
            paid_str = item.get("paid_on") or "already settled"
            return _action_reply(
                f"{cp} ({amt}) is already marked as paid ({paid_str}).",
                [],
            )

        if not matched:
            return _action_reply(
                f"I couldn't find an open entry matching \"{raw_target}\" to mark as paid.",
                [],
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
            amt = _format_money(one["amount"], one["currency"])
            cp = one["counterparty"] or "this entry"
            reply_text = (
                f"Ready to mark {cp} ({amt}, issued {one['issued_on']}) as paid on "
                f"{target_date.isoformat()}. Click Confirm below or reply \"yes\" to update your ledger."
            )
        else:
            names = ", ".join(a["counterparty"] or "entry" for a in actions)
            reply_text = (
                f"Ready to mark {len(actions)} open entries ({names}) as paid on "
                f"{target_date.isoformat()}. Click Confirm below or reply \"yes\" to update your ledger."
            )
        return _action_reply(reply_text, actions)

    # 2. Mark unpaid / reopen
    if match := _MARK_OPEN_RE.match(text):
        raw_target = (match.group("target1") or match.group("target2") or "").strip()
        period_entries, period_end, all_entries = _load_candidate_entries(
            pool,
            month,
            start_date=start_date,
            end_date=end_date,
            currency=currency,
            user_id=user_id,
        )
        paid_period = [e for e in period_entries if not _entry_is_open(e, period_end)]
        needle = _clean_target_phrase(raw_target)
        hits = (
            _resolve_from_history(paid_period, history)[:1]
            if _PRONOUN_SINGLE_RE.match(raw_target)
            else _match_entries_by_query(paid_period, needle)
            or _match_entries_by_query([e for e in all_entries if not _entry_is_open(e)], needle)
        )
        if not hits:
            already_open = (
                _resolve_from_history(period_entries, history)[:1]
                if _PRONOUN_SINGLE_RE.match(raw_target)
                else _match_entries_by_query(period_entries, needle)
                or _match_entries_by_query(all_entries, needle)
            )
            if already_open:
                open_item = already_open[0]
                cp = open_item.get("counterparty") or open_item.get("description") or "That entry"
                amt = _format_money(open_item.get("amount"), open_item.get("currency"))
                return _action_reply(
                    f"{cp} ({amt}) is already marked as open (unpaid).",
                    [],
                )
            return _action_reply(
                f"I couldn't find a paid entry matching \"{raw_target}\" to reopen.",
                [],
            )
        if len(hits) > 1:
            return _disambiguate_entries_reply("reopen", raw_target, hits)
        item = hits[0]
        cp = item.get("counterparty") or "entry"
        amt = _format_money(item.get("amount"), item.get("currency"))
        action = _build_entry_action(
            item,
            action_type="mark_open",
            label=f"Mark {cp} as open",
            change_summary="Status: Paid -> Open (unpaid)",
            status="open",
            clear_paid_on=True,
        )
        return _action_reply(
            f"Ready to reopen {cp} ({amt}) as unpaid. Click Confirm below or reply \"yes\" to update your ledger.",
            [action],
        )

    # 3. Set monthly category budget
    if match := _SET_BUDGET_RE.match(text):
        raw_cat = (match.group("cat1") or match.group("cat2") or "").strip()
        limit_val = _parse_money(match.group("amt") or "")
        if not raw_cat or limit_val is None:
            return None
        resolved_cat = infer_category(None, raw_cat, "expense", existing=raw_cat) or raw_cat.lower()
        target_curr = currency.strip().upper()
        if sym := match.group("sym"):
            target_curr = _clean_currency(sym) or target_curr
        elif code := (match.group("code_before") or match.group("code_after")):
            up = code.upper()
            if up not in _ISO_CURRENCIES:
                return _unsupported_currency_reply(up)
            target_curr = up
        if target_curr not in _ISO_CURRENCIES:
            return _unsupported_currency_reply(target_curr)
        action = ProposedAction(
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
            [action],
        )

    # 3b. Recurring subscription actions (create, update, cancel, pause, resume, delete)
    if sub_cmd := parse_subscription_command(text, month=month, default_currency=currency):
        sub_plan = ActionPlanArgs.model_validate(normalize_action_plan_args(sub_cmd))
        sub_reply = _resolve_subscription_action(
            pool,
            sub_plan,
            month,
            history=history,
            currency=currency,
            user_id=user_id,
        )
        # For ambiguous bare price edits like "update Acme to $50" without subscription/cadence keywords,
        # only intercept if a matching subscription exists; otherwise let entry handlers try.
        is_ambiguous_price_edit = (
            sub_plan.action_type == "update_subscription"
            and sub_plan.cadence_unit is None
            and sub_plan.billing_day is None
            and sub_plan.billing_month is None
            and not re.search(r"\b(?:subscription|plan|membership|recurring)\b", text, re.IGNORECASE)
        )
        if sub_reply.get("proposed_actions") or not is_ambiguous_price_edit:
            return sub_reply

    # 4. Update entry category
    if match := _UPDATE_CATEGORY_RE.match(text):
        raw_target = (match.group("target1") or match.group("target2") or "").strip()
        raw_cat = (match.group("cat1") or match.group("cat2") or "").strip()
        period_entries, _, all_entries = _load_candidate_entries(
            pool,
            month,
            start_date=start_date,
            end_date=end_date,
            currency=currency,
            user_id=user_id,
        )
        needle = _clean_target_phrase(raw_target)
        hits = (
            _resolve_from_history(period_entries, history)[:1]
            if _PRONOUN_SINGLE_RE.match(raw_target)
            else _match_entries_by_query(period_entries, needle)
            or _match_entries_by_query(all_entries, needle)
        )
        if not hits:
            return _action_reply(
                f"I couldn't find an entry matching \"{raw_target}\" to recategorize.",
                [],
            )
        if len(hits) > 1:
            return _disambiguate_entries_reply("update", raw_target, hits)
        item = hits[0]
        cp = item.get("counterparty") or "entry"
        new_cat = (
            infer_category(None, raw_cat, item.get("direction"), existing=raw_cat)
            or raw_cat.lower()
        )
        old_cat = item.get("category") or "uncategorized"
        action = _build_entry_action(
            item,
            action_type="update_entry",
            label=f"Update {cp} category",
            change_summary=f"Category: {old_cat} -> {new_cat}",
            category=new_cat,
        )
        return _action_reply(
            f"Ready to change {cp}'s category from {old_cat} to {new_cat}. "
            "Click Confirm below or reply \"yes\" to apply.",
            [action],
        )

    # 5. Update entry amount
    if match := _UPDATE_AMOUNT_RE.match(text):
        raw_target = (match.group("target") or "").strip()
        new_amt = _parse_money(match.group("amt") or "")
        if new_amt is None:
            return None
        explicit_curr: str | None = None
        if sym := match.group("sym"):
            explicit_curr = _clean_currency(sym)
        elif code := (match.group("code_before") or match.group("code_after")):
            up = code.upper()
            if up not in _ISO_CURRENCIES:
                return _unsupported_currency_reply(up)
            explicit_curr = up
        period_entries, _, all_entries = _load_candidate_entries(
            pool,
            month,
            start_date=start_date,
            end_date=end_date,
            currency=currency,
            user_id=user_id,
        )
        needle = _clean_target_phrase(raw_target)
        hits = (
            _resolve_from_history(period_entries, history)[:1]
            if _PRONOUN_SINGLE_RE.match(raw_target)
            else _match_entries_by_query(period_entries, needle)
            or _match_entries_by_query(all_entries, needle)
        )
        if not hits:
            return _action_reply(
                f"I couldn't find an entry matching \"{raw_target}\" to update.",
                [],
            )
        if len(hits) > 1:
            return _disambiguate_entries_reply("update", raw_target, hits)
        item = hits[0]
        cp = item.get("counterparty") or "entry"
        old_curr = str(item.get("currency") or currency).upper()
        new_curr = explicit_curr or old_curr
        old_amt_str = _format_money(item.get("amount"), old_curr)
        new_amt_str = _format_money(new_amt, new_curr)
        action = _build_entry_action(
            item,
            action_type="update_entry",
            label=f"Update {cp} amount",
            change_summary=f"Amount: {old_amt_str} -> {new_amt_str}",
            amount=new_amt,
            currency=explicit_curr,
        )
        return _action_reply(
            f"Ready to update {cp} from {old_amt_str} to {new_amt_str}. "
            "Click Confirm below or reply \"yes\" to save.",
            [action],
        )

    # 6. Delete entry
    if match := _DELETE_ENTRY_RE.match(text):
        raw_target = (match.group("target") or "").strip()
        needle = _clean_target_phrase(raw_target)
        if _is_wildcard_destructive_target(raw_target, needle):
            return _action_reply(
                "Bulk deletion of all entries is not supported. Please specify the exact vendor name, "
                "date, or invoice reference of the entry you want to delete.",
                [],
            )
        period_entries, _, all_entries = _load_candidate_entries(
            pool,
            month,
            start_date=start_date,
            end_date=end_date,
            currency=currency,
            user_id=user_id,
        )
        hits = (
            _resolve_from_history(period_entries, history)
            if _PRONOUN_SINGLE_RE.match(raw_target)
            else _match_entries_by_query(period_entries, needle)
            or _match_entries_by_query(all_entries, needle)
        )
        if not hits:
            return _action_reply(
                f"I couldn't find an entry matching \"{raw_target}\" to delete.",
                [],
            )
        if len(hits) > 1:
            return _disambiguate_entries_reply("delete", raw_target, hits)
        item = hits[0]
        cp = item.get("counterparty") or "entry"
        amt_str = _format_money(item.get("amount"), item.get("currency"))
        action = _build_entry_action(
            item,
            action_type="delete_entry",
            label=f"Delete {cp}",
            change_summary=f"Remove {cp} ({amt_str}) from your ledger",
        )
        return _action_reply(
            f"Ready to delete {cp} ({amt_str}, issued {item.get('issued_on')}). "
            "Click Confirm below or reply \"yes\" to remove it from your ledger.",
            [action],
        )

    # 7. Create manual entry (fallback when LLM did not emit propose_ledger_action)
    if match := _CREATE_ENTRY_RE.match(text):
        body = match.group("body").strip()
        amt_match = _AMOUNT_TOKEN_RE.search(body)
        if not amt_match:
            if bad_curr := _detect_unsupported_currency(body):
                return _unsupported_currency_reply(bad_curr)
            return None
        raw_amt = amt_match.group("amt1") or amt_match.group("amt2") or amt_match.group("amt3")
        parsed_amt = _parse_money(raw_amt or "")
        if parsed_amt is None:
            return None

        resolved_curr = currency.strip().upper()
        if sym := amt_match.group("sym"):
            resolved_curr = _clean_currency(sym) or resolved_curr
        elif code := (amt_match.group("code_before") or amt_match.group("code_after")):
            up = code.upper()
            if up not in _ISO_CURRENCIES:
                return _unsupported_currency_reply(up)
            resolved_curr = up
        if resolved_curr not in _ISO_CURRENCIES:
            return _unsupported_currency_reply(resolved_curr)

        is_income = bool(
            re.search(
                r"\b(?:income|salary|freelance|revenue|received|payment\s+from|client"
                r"|refund|cashback|dividends?|rebate)\b",
                body,
                re.IGNORECASE,
            )
        )
        direction = "income" if is_income else "expense"
        is_open = bool(re.search(r"\b(?:unpaid|open|pending|due)\b", body, re.IGNORECASE))
        status = "open" if is_open else "paid"
        year_hint = _default_year_from_month(month)
        entry_date = _parse_target_date(body, default_year=year_hint)

        body_no_dates = _strip_date_phrases(body)
        cp_match = re.search(
            r"\b(?:at|from|to|with)\s+([A-Za-z0-9][A-Za-z0-9 &'.-]{1,50}?)"
            r"(?=\s+(?:for|on|at|today|yesterday|\d{4}-\d{2}-\d{2})|$)",
            body_no_dates,
            re.IGNORECASE,
        ) or re.search(
            r"\bfor\s+([A-Za-z][A-Za-z0-9 &'.-]{1,50}?)"
            r"(?=\s+(?:on|at|today|yesterday|\d{4}-\d{2}-\d{2})|$)",
            body_no_dates,
            re.IGNORECASE,
        )
        counterparty = cp_match.group(1).strip(" ,.;:") if cp_match else None
        if counterparty and counterparty == counterparty.lower():
            counterparty = counterparty.title()

        remainder = body[: amt_match.start()] + " " + body[amt_match.end() :]
        remainder = _strip_date_phrases(remainder)
        remainder = re.sub(
            r"\b(?:record|recor|basically|actually|i\s+paid|i\s+spent|i\s+bought|i\s+received"
            r"|expense|income|entry|transaction|paid|unpaid|open|pending|for)\b",
            " ",
            remainder,
            flags=re.IGNORECASE,
        )
        remainder = re.sub(r"^[,.;:\s]+|[,.;:\s]+$", "", remainder)
        description = " ".join(remainder.split()).strip() or (counterparty or "Manual entry")
        if not counterparty:
            counterparty = description[:80]

        inferred_cat = infer_category(counterparty, description, direction) or (
            "income" if direction == "income" else "other"
        )
        return _build_create_entry_reply(
            counterparty=counterparty,
            amount=parsed_amt,
            currency=resolved_curr,
            category=inferred_cat,
            direction=direction,
            status=status,
            issued_on=entry_date,
            paid_on=entry_date if status == "paid" else None,
            description=description,
        )

    # 8. Short follow-up category correction on a recently proposed unsaved create_entry draft
    if (recent_draft := _extract_recent_draft_from_history(history)) and (
        cat_match := _SHORT_CAT_CORRECTION_RE.match(text)
    ):
        raw_cat = cat_match.group("cat").strip()
        direction = recent_draft.get("direction") or "expense"
        resolved_cat = infer_category(None, raw_cat, direction, existing=raw_cat)
        if resolved_cat:
            parsed_amt = _parse_money(recent_draft.get("amount") or "")
            if parsed_amt is not None:
                year_hint = _default_year_from_month(month)
                issued = (
                    _safe_iso_date(recent_draft.get("issued_on"), default_year=year_hint)
                    or ledger_today()
                )
                status = recent_draft.get("status") or "paid"
                paid = (
                    None
                    if status == "open"
                    else (
                        _safe_iso_date(recent_draft.get("paid_on"), default_year=year_hint) or issued
                    )
                )
                cp = recent_draft.get("counterparty") or "Manual entry"
                desc = recent_draft.get("description") or cp
                return _build_create_entry_reply(
                    counterparty=cp,
                    amount=parsed_amt,
                    currency=(recent_draft.get("currency") or currency).upper(),
                    category=resolved_cat,
                    direction=direction,
                    status=status,
                    issued_on=issued,
                    paid_on=paid,
                    description=desc,
                )

    return None


def resolve_action_plan(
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
    """Resolve an LLM-planned `propose_ledger_action` tool call against real PostgreSQL entries."""
    if plan.action_type in _SUBSCRIPTION_ACTION_TYPES:
        return _resolve_subscription_action(
            pool,
            plan,
            month,
            history=history,
            currency=currency,
            user_id=user_id,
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

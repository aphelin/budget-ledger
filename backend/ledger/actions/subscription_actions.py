"""Subscription action builders and create/update/pause/resume/cancel/delete resolvers."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from psycopg_pool import ConnectionPool

from ledger.actions.matchers import (
    _PRONOUN_SINGLE_RE,
    _disambiguate_subscriptions_reply,
    _is_wildcard_destructive_target,
    _load_subscriptions,
    _match_subscriptions_by_query,
    _resolve_subscription_from_history,
)
from ledger.actions.parsers import (
    _clean_sub_target,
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
from ledger.fx import convert_amount
from ledger.schemas import CadenceUnit, ProposedAction, SubscriptionStatus, ledger_today
from ledger.subscriptions import (
    annual_equivalent_amount,
    first_occurrence,
    format_cadence_label,
    format_schedule_summary,
    monthly_equivalent_amount,
    next_occurrence,
)


def _recompute_preview_next_charge(
    *,
    old_status: str,
    new_status: str,
    cadence_changed: bool,
    start_on: date,
    old_next: date,
    last_charged: date | None,
    new_unit: CadenceUnit,
    new_interval: int,
    new_billing_day: int | None,
    new_billing_month: int | None,
    explicit_next: date | None,
    ref_today: date,
) -> date:
    if explicit_next is not None:
        return explicit_next
    if new_status == "active" and old_status in {"paused", "cancelled"}:
        if cadence_changed:
            candidate = (
                next_occurrence(last_charged, new_unit, new_interval, new_billing_day, new_billing_month)
                if last_charged is not None
                else first_occurrence(start_on, new_unit, new_interval, new_billing_day, new_billing_month)
            )
        else:
            candidate = old_next
        guard = 0
        while candidate < ref_today and guard < 1000:
            candidate = next_occurrence(candidate, new_unit, new_interval, new_billing_day, new_billing_month)
            guard += 1
        return candidate
    if cadence_changed:
        candidate = (
            next_occurrence(last_charged, new_unit, new_interval, new_billing_day, new_billing_month)
            if last_charged is not None
            else first_occurrence(start_on, new_unit, new_interval, new_billing_day, new_billing_month)
        )
        if old_next >= ref_today:
            guard = 0
            while candidate < ref_today and guard < 1000:
                candidate = next_occurrence(candidate, new_unit, new_interval, new_billing_day, new_billing_month)
                guard += 1
        return candidate
    return old_next


def _build_subscription_action(
    *,
    action_type: Literal[
        "create_subscription",
        "update_subscription",
        "cancel_subscription",
        "pause_subscription",
        "resume_subscription",
        "delete_subscription",
    ],
    label: str,
    change_summary: str,
    counterparty: str,
    description: str,
    category: str,
    direction: Literal["income", "expense"],
    amount: Decimal,
    currency: str,
    workspace_currency: str,
    cadence_unit: CadenceUnit,
    cadence_interval: int,
    billing_day: int | None,
    billing_month: int | None,
    start_on: date,
    next_charge_on: date,
    subscription_status: SubscriptionStatus,
    subscription_id: UUID | None = None,
    previous_cadence_label: str | None = None,
    previous_amount: Decimal | None = None,
) -> dict[str, Any]:
    quant_amt = amount.quantize(Decimal("0.01"))
    src_curr = currency.strip().upper()
    ws_curr = workspace_currency.strip().upper()
    base_amt = convert_amount(quant_amt, src_curr, ws_curr)
    monthly_eq = monthly_equivalent_amount(base_amt, cadence_unit, cadence_interval)
    cadence_lbl = format_cadence_label(cadence_unit, cadence_interval, billing_day, billing_month)
    sched_sum = format_schedule_summary(cadence_unit, cadence_interval, billing_day, billing_month)

    return ProposedAction(
        action_type=action_type,
        label=label,
        change_summary=change_summary,
        subscription_id=subscription_id,
        subscription_status=subscription_status,
        counterparty=counterparty,
        description=description,
        category=category,
        direction=direction,
        amount=quant_amt,
        currency=src_curr,
        base_amount=base_amt,
        base_currency=ws_curr,
        cadence_unit=cadence_unit,
        cadence_interval=cadence_interval,
        cadence_label=cadence_lbl,
        schedule_summary=sched_sum,
        billing_day=billing_day,
        billing_month=billing_month,
        start_on=start_on,
        next_charge_on=next_charge_on,
        previous_cadence_label=previous_cadence_label,
        previous_amount=previous_amount.quantize(Decimal("0.01")) if previous_amount is not None else None,
        monthly_equivalent=monthly_eq,
    ).model_dump(mode="json")


def _resolve_create_subscription(
    plan: ActionPlanArgs,
    *,
    target_raw: str,
    year_hint: int,
    ws_curr: str,
    ref_today: date,
) -> dict[str, Any]:
    resolved_curr = (plan.currency or ws_curr).strip().upper()
    if resolved_curr not in _ISO_CURRENCIES:
        return _unsupported_currency_reply(resolved_curr)
    if ws_curr not in _ISO_CURRENCIES:
        return _unsupported_currency_reply(ws_curr)
    parsed_amt = _parse_money(plan.amount or "")
    if parsed_amt is None:
        return _action_reply(
            'Please include the subscription amount (for example: "Add a Netflix subscription '
            '$15.99 monthly on the 4th").',
            [],
        )
    cp = (plan.counterparty or target_raw or plan.description or "").strip()
    if not cp:
        return _action_reply(
            'Please include the vendor or plan name (for example: "Add a Netflix subscription '
            '$15.99 monthly on the 4th").',
            [],
        )
    direction: Literal["income", "expense"] = plan.direction or "expense"
    desc = (plan.description or f"{cp} subscription").strip()
    desc_for_cat = re.sub(r"\bsubscriptions?\b", " ", desc, flags=re.IGNORECASE).strip()
    cat = (
        infer_category(cp, None, direction, existing=plan.category)
        or infer_category(cp, desc_for_cat or None, direction, existing=plan.category)
        or infer_category(cp, desc, direction, existing=plan.category)
        or ("income" if direction == "income" else "software")
    )
    unit: CadenceUnit = plan.cadence_unit or "month"
    if plan.cadence_interval is not None and not (1 <= plan.cadence_interval <= 366):
        return _action_reply("Billing interval must be a whole number between 1 and 366.", [])
    interval = plan.cadence_interval or 1

    if plan.start_on:
        start_d_parsed = _safe_iso_date(plan.start_on, default_year=year_hint)
        if start_d_parsed is None:
            return _action_reply(
                "Billing start date is out of range. Please use a date between 1900-01-01 and 9998-12-31.",
                [],
            )
        start_d = start_d_parsed
    else:
        start_d = ref_today

    if plan.next_charge_on:
        explicit_next = _safe_iso_date(plan.next_charge_on, default_year=year_hint)
        if explicit_next is None:
            return _action_reply(
                "Next billing date is out of range. Please use a date between 1900-01-01 and 9998-12-31.",
                [],
            )
    else:
        explicit_next = None

    billing_day = plan.billing_day
    billing_month = plan.billing_month
    if unit in {"day", "week"}:
        billing_day = None
        billing_month = None
    elif unit == "month":
        billing_month = None
        if billing_day is None:
            billing_day = (explicit_next or start_d).day
    elif unit == "year":
        anchor = explicit_next or start_d
        if billing_day is None:
            billing_day = anchor.day
        if billing_month is None:
            billing_month = anchor.month

    try:
        next_d = explicit_next or first_occurrence(
            start_d, unit, interval, billing_day, billing_month
        )
    except (ValueError, OverflowError):
        return _action_reply(
            "Billing date exceeds the supported calendar range (year 9999). Please choose an earlier date.",
            [],
        )
    base_amt = convert_amount(parsed_amt, resolved_curr, ws_curr)
    annual_cost = annual_equivalent_amount(base_amt, unit, interval)
    cadence_lbl = format_cadence_label(unit, interval, billing_day, billing_month)
    sched_sum = format_schedule_summary(unit, interval, billing_day, billing_month)
    amt_str = _format_money(parsed_amt, resolved_curr)
    annual_str = _format_money(annual_cost, ws_curr)

    act = _build_subscription_action(
        action_type="create_subscription",
        label=f"Add {cp} subscription ({amt_str})",
        change_summary=f"{cadence_lbl} · Next charge {next_d.isoformat()} · {annual_str}/yr",
        counterparty=cp,
        description=desc,
        category=cat,
        direction=direction,
        amount=parsed_amt,
        currency=resolved_curr,
        workspace_currency=ws_curr,
        cadence_unit=unit,
        cadence_interval=interval,
        billing_day=billing_day,
        billing_month=billing_month,
        start_on=start_d,
        next_charge_on=next_d,
        subscription_status="active",
    )
    return _action_reply(
        f"Ready to add {cp} ({amt_str}, {sched_sum.lower()}, next charge {next_d.isoformat()}, "
        f"{annual_str}/yr). Click Confirm below or reply \"yes\" to save this subscription.",
        [act],
    )


def _resolve_subscription_action(
    pool: ConnectionPool,
    plan: ActionPlanArgs,
    month: str,
    *,
    history: list[dict[str, str]] | None = None,
    currency: str = "USD",
    user_id: UUID = DEMO_USER_ID,
) -> dict[str, Any]:
    action_type = plan.action_type
    target_raw = (plan.target_query or plan.counterparty or "").strip()
    year_hint = _default_year_from_month(month)
    ws_curr = currency.strip().upper()
    ref_today = ledger_today()

    if action_type == "create_subscription":
        return _resolve_create_subscription(
            plan,
            target_raw=target_raw,
            year_hint=year_hint,
            ws_curr=ws_curr,
            ref_today=ref_today,
        )

    if action_type == "update_subscription" and plan.currency:
        cand_curr = plan.currency.strip().upper()
        if cand_curr not in _ISO_CURRENCIES:
            return _unsupported_currency_reply(cand_curr)

    if _is_wildcard_destructive_target(target_raw, _clean_sub_target(target_raw)):
        verb_label = {
            "cancel_subscription": "cancellation",
            "delete_subscription": "deletion",
            "pause_subscription": "pausing",
            "resume_subscription": "resuming",
            "update_subscription": "updating",
        }.get(action_type, "modification")
        return _action_reply(
            f"Bulk {verb_label} of all subscriptions is not supported. Please specify the exact subscription name.",
            [],
        )

    subscriptions = _load_subscriptions(pool, currency=ws_curr, user_id=user_id)
    prefer_map: dict[str, tuple[str, ...]] = {
        "pause_subscription": ("active", "paused", "cancelled"),
        "cancel_subscription": ("active", "paused", "cancelled"),
        "resume_subscription": ("paused", "cancelled", "active"),
        "update_subscription": ("active", "paused", "cancelled"),
        "delete_subscription": ("active", "paused", "cancelled"),
    }
    preferred = prefer_map.get(action_type, ("active", "paused", "cancelled"))
    if not target_raw or _PRONOUN_SINGLE_RE.match(target_raw):
        hits = _resolve_subscription_from_history(subscriptions, history)
    else:
        hits = _match_subscriptions_by_query(subscriptions, target_raw, prefer_statuses=preferred)

    if not hits:
        return _action_reply(
            f'I could not find a subscription matching "{target_raw or "that plan"}" in your workspace.',
            [],
        )
    if len(hits) > 1:
        # For state-transition actions, narrow to actionable status when unambiguous;
        # otherwise always require disambiguation rather than blindly acting on hits[0].
        if action_type == "pause_subscription":
            actionable = [s for s in hits if str(s.get("status") or "").lower() == "active"]
            if len(actionable) == 1:
                hits = actionable
        elif action_type == "resume_subscription":
            actionable = [s for s in hits if str(s.get("status") or "").lower() in {"paused", "cancelled"}]
            if len(actionable) == 1:
                hits = actionable
        elif action_type == "cancel_subscription":
            actionable = [s for s in hits if str(s.get("status") or "").lower() != "cancelled"]
            if len(actionable) == 1:
                hits = actionable
        if len(hits) > 1:
            verb = {
                "cancel_subscription": "cancel",
                "delete_subscription": "delete",
                "pause_subscription": "pause",
                "resume_subscription": "resume",
                "update_subscription": "update",
            }.get(action_type, "update")
            return _disambiguate_subscriptions_reply(verb, target_raw or "that plan", hits)

    sub = hits[0]
    sub_id = UUID(str(sub["id"]))
    cp = str(sub.get("counterparty") or "Subscription")
    old_status: SubscriptionStatus = sub.get("status") or "active"
    old_unit: CadenceUnit = sub.get("cadence_unit") or "month"
    old_interval = int(sub.get("cadence_interval") or 1)
    old_bday = sub.get("billing_day")
    old_bmonth = sub.get("billing_month")
    old_amount = Decimal(str(sub["amount"])).quantize(Decimal("0.01"))
    old_curr = str(sub.get("currency") or ws_curr).upper()
    old_direction: Literal["income", "expense"] = sub.get("direction") or "expense"
    old_desc = str(sub.get("description") or f"{cp} subscription")
    old_cat = str(sub.get("category") or "software")
    old_start = _safe_iso_date(str(sub.get("start_on") or "")) or ref_today
    old_next = _safe_iso_date(str(sub.get("next_charge_on") or "")) or ref_today
    old_last = _safe_iso_date(str(sub.get("last_charged_on") or "")) if sub.get("last_charged_on") else None
    old_cadence_lbl = str(
        sub.get("cadence_label") or format_cadence_label(old_unit, old_interval, old_bday, old_bmonth)
    )
    if old_curr not in _ISO_CURRENCIES:
        return _unsupported_currency_reply(old_curr)
    if ws_curr not in _ISO_CURRENCIES:
        return _unsupported_currency_reply(ws_curr)
    old_base = convert_amount(old_amount, old_curr, ws_curr)
    old_monthly_eq = monthly_equivalent_amount(old_base, old_unit, old_interval)
    old_annual = annual_equivalent_amount(old_base, old_unit, old_interval)

    if action_type == "pause_subscription":
        if old_status == "paused":
            return _action_reply(f"{cp} ({old_cadence_lbl}) is already paused.", [])
        if old_status == "cancelled":
            return _action_reply(
                f'{cp} is currently cancelled. Say "Resume {cp}" if you want to reactivate it.',
                [],
            )
        held_mo = _format_money(old_monthly_eq, ws_curr)
        held_yr = _format_money(old_annual, ws_curr)
        act = _build_subscription_action(
            action_type="pause_subscription",
            label=f"Pause {cp}",
            change_summary=f"Status: Active -> Paused · Holds {held_mo}/mo ({held_yr}/yr)",
            counterparty=cp,
            description=old_desc,
            category=old_cat,
            direction=old_direction,
            amount=old_amount,
            currency=old_curr,
            workspace_currency=ws_curr,
            cadence_unit=old_unit,
            cadence_interval=old_interval,
            billing_day=old_bday,
            billing_month=old_bmonth,
            start_on=old_start,
            next_charge_on=old_next,
            subscription_status="paused",
            subscription_id=sub_id,
            previous_cadence_label=old_cadence_lbl,
            previous_amount=old_amount,
        )
        return _action_reply(
            f"Ready to pause {cp} ({_format_money(old_amount, old_curr)}, {old_cadence_lbl}). "
            "Future auto-charges will pause while past entries remain intact. Click Confirm below "
            'or reply "yes" to apply.',
            [act],
        )

    if action_type == "resume_subscription":
        if old_status == "active":
            return _action_reply(
                f"{cp} ({old_cadence_lbl}) is already active with next charge on {old_next.isoformat()}.",
                [],
            )
        if plan.next_charge_on:
            explicit_resume_next = _safe_iso_date(plan.next_charge_on, default_year=year_hint)
            if explicit_resume_next is None:
                return _action_reply(
                    "Next billing date is out of range. Please use a date between 1900-01-01 and 9998-12-31.",
                    [],
                )
        else:
            explicit_resume_next = None
        try:
            resumed_next = _recompute_preview_next_charge(
                old_status=old_status,
                new_status="active",
                cadence_changed=False,
                start_on=old_start,
                old_next=old_next,
                last_charged=old_last,
                new_unit=old_unit,
                new_interval=old_interval,
                new_billing_day=old_bday,
                new_billing_month=old_bmonth,
                explicit_next=explicit_resume_next,
                ref_today=ref_today,
            )
        except (ValueError, OverflowError):
            return _action_reply(
                "Billing date exceeds the supported calendar range (year 9999). Please specify a valid next charge date.",
                [],
            )
        act = _build_subscription_action(
            action_type="resume_subscription",
            label=f"Resume {cp}",
            change_summary=f"Status: {old_status.title()} -> Active · Next charge {resumed_next.isoformat()}",
            counterparty=cp,
            description=old_desc,
            category=old_cat,
            direction=old_direction,
            amount=old_amount,
            currency=old_curr,
            workspace_currency=ws_curr,
            cadence_unit=old_unit,
            cadence_interval=old_interval,
            billing_day=old_bday,
            billing_month=old_bmonth,
            start_on=old_start,
            next_charge_on=resumed_next,
            subscription_status="active",
            subscription_id=sub_id,
            previous_cadence_label=old_cadence_lbl,
            previous_amount=old_amount,
        )
        return _action_reply(
            f"Ready to resume {cp} ({_format_money(old_amount, old_curr)}, {old_cadence_lbl}, "
            f"next charge {resumed_next.isoformat()}). Click Confirm below or reply \"yes\" to apply.",
            [act],
        )

    if action_type == "cancel_subscription":
        if old_status == "cancelled":
            return _action_reply(f"{cp} ({old_cadence_lbl}) is already cancelled.", [])
        freed_yr = _format_money(old_annual, ws_curr)
        act = _build_subscription_action(
            action_type="cancel_subscription",
            label=f"Cancel {cp}",
            change_summary=f"Status: {old_status.title()} -> Cancelled · Frees {freed_yr}/yr",
            counterparty=cp,
            description=old_desc,
            category=old_cat,
            direction=old_direction,
            amount=old_amount,
            currency=old_curr,
            workspace_currency=ws_curr,
            cadence_unit=old_unit,
            cadence_interval=old_interval,
            billing_day=old_bday,
            billing_month=old_bmonth,
            start_on=old_start,
            next_charge_on=old_next,
            subscription_status="cancelled",
            subscription_id=sub_id,
            previous_cadence_label=old_cadence_lbl,
            previous_amount=old_amount,
        )
        return _action_reply(
            f"Ready to cancel {cp} ({_format_money(old_amount, old_curr)}, {old_cadence_lbl}), "
            f"freeing {freed_yr}/yr while keeping past history. Click Confirm below or reply \"yes\" to apply.",
            [act],
        )

    if action_type == "delete_subscription":
        amt_str = _format_money(old_amount, old_curr)
        act = _build_subscription_action(
            action_type="delete_subscription",
            label=f"Delete {cp} subscription",
            change_summary=f"Delete {cp} ({amt_str}, {old_cadence_lbl}) · Past ledger entries kept",
            counterparty=cp,
            description=old_desc,
            category=old_cat,
            direction=old_direction,
            amount=old_amount,
            currency=old_curr,
            workspace_currency=ws_curr,
            cadence_unit=old_unit,
            cadence_interval=old_interval,
            billing_day=old_bday,
            billing_month=old_bmonth,
            start_on=old_start,
            next_charge_on=old_next,
            subscription_status=old_status,
            subscription_id=sub_id,
            previous_cadence_label=old_cadence_lbl,
            previous_amount=old_amount,
        )
        return _action_reply(
            f"Ready to delete your {cp} subscription ({amt_str}, {old_cadence_lbl}). Past ledger "
            'entries will be preserved. Click Confirm below or reply "yes" to remove it.',
            [act],
        )

    # update_subscription
    new_cp = (
        plan.counterparty
        if plan.counterparty and plan.counterparty.casefold() != cp.casefold()
        else cp
    )
    new_desc = plan.description if plan.description and plan.description != old_desc else old_desc
    new_dir: Literal["income", "expense"] = plan.direction or old_direction
    new_cat = old_cat
    if plan.category:
        resolved_cat = (
            infer_category(new_cp, new_desc, new_dir, existing=plan.category)
            or plan.category.lower()
        )
        if resolved_cat != old_cat:
            new_cat = resolved_cat

    parsed_new_amt = _parse_money(plan.amount or "") if plan.amount else None
    new_amt = parsed_new_amt if parsed_new_amt is not None else old_amount
    new_curr = plan.currency.strip().upper() if plan.currency else old_curr

    new_unit: CadenceUnit = plan.cadence_unit or old_unit
    if plan.cadence_interval is not None:
        if not (1 <= plan.cadence_interval <= 366):
            return _action_reply("Billing interval must be a whole number between 1 and 366.", [])
        new_interval = plan.cadence_interval
    elif plan.cadence_unit is not None and plan.cadence_unit != old_unit:
        new_interval = 1
    else:
        new_interval = old_interval

    if plan.next_charge_on:
        explicit_next = _safe_iso_date(plan.next_charge_on, default_year=year_hint)
        if explicit_next is None:
            return _action_reply(
                "Next billing date is out of range. Please use a date between 1900-01-01 and 9998-12-31.",
                [],
            )
    else:
        explicit_next = None
    if new_unit in {"day", "week"}:
        new_bday = None
        new_bmonth = None
    elif new_unit == "month":
        new_bmonth = None
        if plan.billing_day is not None:
            new_bday = plan.billing_day
        elif explicit_next is not None:
            new_bday = explicit_next.day
        else:
            new_bday = old_bday or old_next.day
    else:  # year
        anchor = explicit_next or old_next or old_start
        new_bmonth = (
            plan.billing_month
            if plan.billing_month is not None
            else (explicit_next.month if explicit_next is not None else (old_bmonth or anchor.month))
        )
        new_bday = (
            plan.billing_day
            if plan.billing_day is not None
            else (explicit_next.day if explicit_next is not None else (old_bday or anchor.day))
        )

    cadence_changed = (
        new_unit != old_unit
        or new_interval != old_interval
        or new_bday != old_bday
        or new_bmonth != old_bmonth
    )
    try:
        new_next = _recompute_preview_next_charge(
            old_status=old_status,
            new_status=old_status,
            cadence_changed=cadence_changed,
            start_on=old_start,
            old_next=old_next,
            last_charged=old_last,
            new_unit=new_unit,
            new_interval=new_interval,
            new_billing_day=new_bday,
            new_billing_month=new_bmonth,
            explicit_next=explicit_next,
            ref_today=ref_today,
        )
    except (ValueError, OverflowError):
        return _action_reply(
            "Billing date exceeds the supported calendar range (year 9999). Please specify an earlier date.",
            [],
        )
    new_cadence_lbl = format_cadence_label(new_unit, new_interval, new_bday, new_bmonth)

    changes: list[str] = []
    if new_cp != cp:
        changes.append(f"Name: {cp} -> {new_cp}")
    if new_cadence_lbl != old_cadence_lbl:
        changes.append(f"Cadence: {old_cadence_lbl} -> {new_cadence_lbl}")
    if new_bday != old_bday and new_unit == "month":
        changes.append(f"Billing day: {old_bday} -> {new_bday}")
    if new_amt != old_amount or new_curr != old_curr:
        changes.append(
            f"Amount: {_format_money(old_amount, old_curr)} -> {_format_money(new_amt, new_curr)}"
        )
    if new_cat != old_cat:
        changes.append(f"Category: {old_cat} -> {new_cat}")
    if new_desc != old_desc:
        changes.append(f"Description -> {new_desc}")
    if explicit_next is not None and explicit_next != old_next:
        changes.append(f"Next charge: {old_next.isoformat()} -> {explicit_next.isoformat()}")

    if not changes:
        return _action_reply(
            f"I found your {cp} subscription ({_format_money(old_amount, old_curr)}, {old_cadence_lbl}), "
            "but did not see any fields to change. Specify a new cadence, price, billing day, or category.",
            [],
        )

    new_base = convert_amount(new_amt, new_curr, ws_curr)
    new_annual = annual_equivalent_amount(new_base, new_unit, new_interval)
    annual_delta = (new_annual - old_annual).quantize(Decimal("0.01"))
    if annual_delta != 0:
        sign = "+" if annual_delta > 0 else "-"
        changes.append(f"Annual impact: {sign}{_format_money(abs(annual_delta), ws_curr)}/yr")

    summary_line = " · ".join(changes)
    act = _build_subscription_action(
        action_type="update_subscription",
        label=f"Update {cp} subscription",
        change_summary=summary_line,
        counterparty=new_cp,
        description=new_desc,
        category=new_cat,
        direction=new_dir,
        amount=new_amt,
        currency=new_curr,
        workspace_currency=ws_curr,
        cadence_unit=new_unit,
        cadence_interval=new_interval,
        billing_day=new_bday,
        billing_month=new_bmonth,
        start_on=old_start,
        next_charge_on=new_next,
        subscription_status=old_status,
        subscription_id=sub_id,
        previous_cadence_label=old_cadence_lbl,
        previous_amount=old_amount,
    )
    return _action_reply(
        f"Ready to update {cp} ({summary_line.replace('->', 'to')}, next charge {new_next.isoformat()}). "
        'Click Confirm below or reply "yes" to save.',
        [act],
    )

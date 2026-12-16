"""Subscription action builders and create/update/pause/resume/cancel/delete resolvers."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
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
from ledger.categorize import infer_category
from ledger.fx import convert_amount, quantize_money
from ledger.schemas import CadenceUnit, ProposedAction, SubscriptionStatus, ledger_today
from ledger.subscriptions import (
    annual_equivalent_amount,
    first_occurrence,
    format_cadence_label,
    format_schedule_summary,
    monthly_equivalent_amount,
    next_occurrence,
)

SubscriptionActionType = Literal[
    "create_subscription",
    "update_subscription",
    "cancel_subscription",
    "pause_subscription",
    "resume_subscription",
    "delete_subscription",
]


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
    action_type: SubscriptionActionType,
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
    src_curr = currency.strip().upper()
    ws_curr = workspace_currency.strip().upper()
    quant_amt = quantize_money(amount, src_curr)
    base_amt = convert_amount(quant_amt, src_curr, ws_curr)
    monthly_eq = monthly_equivalent_amount(
        base_amt, cadence_unit, cadence_interval, currency=ws_curr
    )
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
        previous_amount=previous_amount,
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
    annual_cost = annual_equivalent_amount(base_amt, unit, interval, currency=ws_curr)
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


_ACTION_VERBS = {
    "cancel_subscription": ("cancel", "cancellation"),
    "delete_subscription": ("delete", "deletion"),
    "pause_subscription": ("pause", "pausing"),
    "resume_subscription": ("resume", "resuming"),
    "update_subscription": ("update", "updating"),
}
# Which statuses an action prefers when several subscriptions match its target.
_PREFERRED_STATUSES = {
    "resume_subscription": ("paused", "cancelled", "active"),
}
_ACTIONABLE_STATUS: dict[str, Callable[[str], bool]] = {
    "pause_subscription": lambda status: status == "active",
    "resume_subscription": lambda status: status in {"paused", "cancelled"},
    "cancel_subscription": lambda status: status != "cancelled",
}
_DATE_RANGE_REPLY = (
    "Next billing date is out of range. Please use a date between 1900-01-01 and 9998-12-31."
)


@dataclass(frozen=True)
class _When:
    today: date
    # Year for dates the user writes without one, from the selected month.
    year_hint: int


@dataclass(frozen=True)
class ExistingSubscription:
    """A stored subscription row read for a Copilot preview, with run-rates in the workspace
    currency."""

    id: UUID
    counterparty: str
    status: SubscriptionStatus
    unit: CadenceUnit
    interval: int
    billing_day: int | None
    billing_month: int | None
    amount: Decimal
    currency: str
    direction: Literal["income", "expense"]
    description: str
    category: str
    start_on: date
    next_charge_on: date
    last_charged_on: date | None
    cadence_label: str
    workspace_currency: str
    monthly_equivalent: Decimal
    annual_equivalent: Decimal

    @classmethod
    def from_row(
        cls, row: dict[str, Any], workspace_currency: str, today: date
    ) -> ExistingSubscription:
        counterparty = str(row.get("counterparty") or "Subscription")
        unit: CadenceUnit = row.get("cadence_unit") or "month"
        interval = int(row.get("cadence_interval") or 1)
        currency = str(row.get("currency") or workspace_currency).upper()
        amount = quantize_money(Decimal(str(row["amount"])), currency)
        base = convert_amount(amount, currency, workspace_currency)
        return cls(
            id=UUID(str(row["id"])),
            counterparty=counterparty,
            status=row.get("status") or "active",
            unit=unit,
            interval=interval,
            billing_day=row.get("billing_day"),
            billing_month=row.get("billing_month"),
            amount=amount,
            currency=currency,
            direction=row.get("direction") or "expense",
            description=str(row.get("description") or f"{counterparty} subscription"),
            category=str(row.get("category") or "software"),
            start_on=_safe_iso_date(str(row.get("start_on") or "")) or today,
            next_charge_on=_safe_iso_date(str(row.get("next_charge_on") or "")) or today,
            last_charged_on=(
                _safe_iso_date(str(row["last_charged_on"])) if row.get("last_charged_on") else None
            ),
            cadence_label=str(
                row.get("cadence_label")
                or format_cadence_label(
                    unit, interval, row.get("billing_day"), row.get("billing_month")
                )
            ),
            workspace_currency=workspace_currency,
            monthly_equivalent=monthly_equivalent_amount(
                base, unit, interval, currency=workspace_currency
            ),
            annual_equivalent=annual_equivalent_amount(
                base, unit, interval, currency=workspace_currency
            ),
        )

    @property
    def price(self) -> str:
        return _format_money(self.amount, self.currency)

    def proposed(
        self,
        action_type: SubscriptionActionType,
        label: str,
        change_summary: str,
        **changes: Any,
    ) -> dict[str, Any]:
        """Build the action for this subscription, with ``changes`` over its stored fields."""
        fields: dict[str, Any] = {
            "counterparty": self.counterparty,
            "description": self.description,
            "category": self.category,
            "direction": self.direction,
            "amount": self.amount,
            "currency": self.currency,
            "workspace_currency": self.workspace_currency,
            "cadence_unit": self.unit,
            "cadence_interval": self.interval,
            "billing_day": self.billing_day,
            "billing_month": self.billing_month,
            "start_on": self.start_on,
            "next_charge_on": self.next_charge_on,
            "subscription_status": self.status,
            "subscription_id": self.id,
            "previous_cadence_label": self.cadence_label,
            "previous_amount": self.amount,
        }
        return _build_subscription_action(
            action_type=action_type,
            label=label,
            change_summary=change_summary,
            **{**fields, **changes},
        )


def _find_subscription(
    pool: ConnectionPool,
    plan: ActionPlanArgs,
    target: str,
    *,
    history: list[dict[str, str]] | None,
    currency: str,
    user_id: UUID,
) -> dict[str, Any]:
    """Return the one subscription ``plan`` targets, or a reply explaining why there is none."""
    subscriptions = _load_subscriptions(pool, currency=currency, user_id=user_id)
    if not target or _PRONOUN_SINGLE_RE.match(target):
        hits = _resolve_subscription_from_history(subscriptions, history)
    else:
        preferred = _PREFERRED_STATUSES.get(plan.action_type, ("active", "paused", "cancelled"))
        hits = _match_subscriptions_by_query(subscriptions, target, prefer_statuses=preferred)
    if not hits:
        name = target or "that plan"
        return _action_reply(
            f'I could not find a subscription matching "{name}" in your workspace.', []
        )
    if len(hits) > 1:
        # A status change narrows to the subscriptions it can act on; anything still
        # ambiguous asks the user instead of acting on the first match.
        if can_act := _ACTIONABLE_STATUS.get(plan.action_type):
            narrowed = [s for s in hits if can_act(str(s.get("status") or "").lower())]
            hits = narrowed if len(narrowed) == 1 else hits
    if len(hits) > 1:
        verb = _ACTION_VERBS.get(plan.action_type, ("update", ""))[0]
        return _disambiguate_subscriptions_reply(verb, target or "that plan", hits)
    return hits[0]


def _pause(plan: ActionPlanArgs, sub: ExistingSubscription, when: _When) -> dict[str, Any]:
    if sub.status == "paused":
        return _action_reply(f"{sub.counterparty} ({sub.cadence_label}) is already paused.", [])
    if sub.status == "cancelled":
        return _action_reply(
            f'{sub.counterparty} is currently cancelled. Say "Resume {sub.counterparty}" if you '
            "want to reactivate it.",
            [],
        )
    held_month = _format_money(sub.monthly_equivalent, sub.workspace_currency)
    held_year = _format_money(sub.annual_equivalent, sub.workspace_currency)
    action = sub.proposed(
        "pause_subscription",
        f"Pause {sub.counterparty}",
        f"Status: Active -> Paused · Holds {held_month}/mo ({held_year}/yr)",
        subscription_status="paused",
    )
    return _action_reply(
        f"Ready to pause {sub.counterparty} ({sub.price}, {sub.cadence_label}). Future "
        "auto-charges will pause while past entries remain intact. Click Confirm below "
        'or reply "yes" to apply.',
        [action],
    )


def _resume(plan: ActionPlanArgs, sub: ExistingSubscription, when: _When) -> dict[str, Any]:
    if sub.status == "active":
        return _action_reply(
            f"{sub.counterparty} ({sub.cadence_label}) is already active with next charge on "
            f"{sub.next_charge_on.isoformat()}.",
            [],
        )
    explicit_next = None
    if plan.next_charge_on:
        explicit_next = _safe_iso_date(plan.next_charge_on, default_year=when.year_hint)
        if explicit_next is None:
            return _action_reply(_DATE_RANGE_REPLY, [])
    try:
        next_charge = _recompute_preview_next_charge(
            old_status=sub.status,
            new_status="active",
            cadence_changed=False,
            start_on=sub.start_on,
            old_next=sub.next_charge_on,
            last_charged=sub.last_charged_on,
            new_unit=sub.unit,
            new_interval=sub.interval,
            new_billing_day=sub.billing_day,
            new_billing_month=sub.billing_month,
            explicit_next=explicit_next,
            ref_today=when.today,
        )
    except (ValueError, OverflowError):
        return _action_reply(
            "Billing date exceeds the supported calendar range (year 9999). Please specify a "
            "valid next charge date.",
            [],
        )
    action = sub.proposed(
        "resume_subscription",
        f"Resume {sub.counterparty}",
        f"Status: {sub.status.title()} -> Active · Next charge {next_charge.isoformat()}",
        next_charge_on=next_charge,
        subscription_status="active",
    )
    return _action_reply(
        f"Ready to resume {sub.counterparty} ({sub.price}, {sub.cadence_label}, next charge "
        f'{next_charge.isoformat()}). Click Confirm below or reply "yes" to apply.',
        [action],
    )


def _cancel(plan: ActionPlanArgs, sub: ExistingSubscription, when: _When) -> dict[str, Any]:
    if sub.status == "cancelled":
        return _action_reply(f"{sub.counterparty} ({sub.cadence_label}) is already cancelled.", [])
    freed_year = _format_money(sub.annual_equivalent, sub.workspace_currency)
    action = sub.proposed(
        "cancel_subscription",
        f"Cancel {sub.counterparty}",
        f"Status: {sub.status.title()} -> Cancelled · Frees {freed_year}/yr",
        subscription_status="cancelled",
    )
    return _action_reply(
        f"Ready to cancel {sub.counterparty} ({sub.price}, {sub.cadence_label}), freeing "
        f'{freed_year}/yr while keeping past history. Click Confirm below or reply "yes" to apply.',
        [action],
    )


def _delete(plan: ActionPlanArgs, sub: ExistingSubscription, when: _When) -> dict[str, Any]:
    action = sub.proposed(
        "delete_subscription",
        f"Delete {sub.counterparty} subscription",
        f"Delete {sub.counterparty} ({sub.price}, {sub.cadence_label}) · Past ledger entries kept",
    )
    return _action_reply(
        f"Ready to delete your {sub.counterparty} subscription ({sub.price}, "
        f"{sub.cadence_label}). Past ledger entries will be preserved. Click Confirm below or "
        'reply "yes" to remove it.',
        [action],
    )


def _new_schedule(
    plan: ActionPlanArgs, sub: ExistingSubscription, explicit_next: date | None
) -> tuple[CadenceUnit, int, int | None, int | None]:
    """Return the cadence unit, interval, billing day and billing month after an update."""
    unit: CadenceUnit = plan.cadence_unit or sub.unit
    if plan.cadence_interval is not None:
        interval = plan.cadence_interval
    elif plan.cadence_unit is not None and plan.cadence_unit != sub.unit:
        interval = 1
    else:
        interval = sub.interval
    if unit in {"day", "week"}:
        return unit, interval, None, None
    if unit == "month":
        if plan.billing_day is not None:
            day = plan.billing_day
        elif explicit_next is not None:
            day = explicit_next.day
        else:
            day = sub.billing_day or sub.next_charge_on.day
        return unit, interval, day, None
    anchor = explicit_next or sub.next_charge_on
    month = plan.billing_month or (explicit_next.month if explicit_next else None)
    day = plan.billing_day or (explicit_next.day if explicit_next else None)
    return (
        unit,
        interval,
        day or sub.billing_day or anchor.day,
        month or sub.billing_month or anchor.month,
    )


def _update(plan: ActionPlanArgs, sub: ExistingSubscription, when: _When) -> dict[str, Any]:
    name = (
        plan.counterparty
        if plan.counterparty and plan.counterparty.casefold() != sub.counterparty.casefold()
        else sub.counterparty
    )
    description = plan.description or sub.description
    direction: Literal["income", "expense"] = plan.direction or sub.direction
    category = sub.category
    if plan.category:
        category = (
            infer_category(name, description, direction, existing=plan.category)
            or plan.category.lower()
        )
    new_currency = plan.currency.strip().upper() if plan.currency else sub.currency
    parsed_amount = _parse_money(plan.amount or "") if plan.amount else None
    amount = (
        sub.amount if parsed_amount is None else quantize_money(parsed_amount, new_currency)
    )
    if plan.cadence_interval is not None and not 1 <= plan.cadence_interval <= 366:
        return _action_reply("Billing interval must be a whole number between 1 and 366.", [])
    explicit_next = None
    if plan.next_charge_on:
        explicit_next = _safe_iso_date(plan.next_charge_on, default_year=when.year_hint)
        if explicit_next is None:
            return _action_reply(_DATE_RANGE_REPLY, [])
    unit, interval, billing_day, billing_month = _new_schedule(plan, sub, explicit_next)
    cadence_changed = (unit, interval, billing_day, billing_month) != (
        sub.unit,
        sub.interval,
        sub.billing_day,
        sub.billing_month,
    )
    try:
        next_charge = _recompute_preview_next_charge(
            old_status=sub.status,
            new_status=sub.status,
            cadence_changed=cadence_changed,
            start_on=sub.start_on,
            old_next=sub.next_charge_on,
            last_charged=sub.last_charged_on,
            new_unit=unit,
            new_interval=interval,
            new_billing_day=billing_day,
            new_billing_month=billing_month,
            explicit_next=explicit_next,
            ref_today=when.today,
        )
    except (ValueError, OverflowError):
        return _action_reply(
            "Billing date exceeds the supported calendar range (year 9999). Please specify an "
            "earlier date.",
            [],
        )
    cadence_label = format_cadence_label(unit, interval, billing_day, billing_month)

    changes: list[str] = []
    if name != sub.counterparty:
        changes.append(f"Name: {sub.counterparty} -> {name}")
    if cadence_label != sub.cadence_label:
        changes.append(f"Cadence: {sub.cadence_label} -> {cadence_label}")
    if billing_day != sub.billing_day and unit == "month":
        changes.append(f"Billing day: {sub.billing_day} -> {billing_day}")
    if amount != sub.amount or new_currency != sub.currency:
        changes.append(f"Amount: {sub.price} -> {_format_money(amount, new_currency)}")
    if category != sub.category:
        changes.append(f"Category: {sub.category} -> {category}")
    if description != sub.description:
        changes.append(f"Description -> {description}")
    if explicit_next is not None and explicit_next != sub.next_charge_on:
        changes.append(
            f"Next charge: {sub.next_charge_on.isoformat()} -> {explicit_next.isoformat()}"
        )
    if not changes:
        return _action_reply(
            f"I found your {sub.counterparty} subscription ({sub.price}, {sub.cadence_label}), "
            "but did not see any fields to change. Specify a new cadence, price, billing day, "
            "or category.",
            [],
        )

    annual = annual_equivalent_amount(
        convert_amount(amount, new_currency, sub.workspace_currency),
        unit,
        interval,
        currency=sub.workspace_currency,
    )
    if delta := annual - sub.annual_equivalent:
        sign = "+" if delta > 0 else "-"
        changes.append(
            f"Annual impact: {sign}{_format_money(abs(delta), sub.workspace_currency)}/yr"
        )
    summary = " · ".join(changes)
    action = sub.proposed(
        "update_subscription",
        f"Update {sub.counterparty} subscription",
        summary,
        counterparty=name,
        description=description,
        category=category,
        direction=direction,
        amount=amount,
        currency=new_currency,
        cadence_unit=unit,
        cadence_interval=interval,
        billing_day=billing_day,
        billing_month=billing_month,
        next_charge_on=next_charge,
    )
    return _action_reply(
        f"Ready to update {sub.counterparty} ({summary.replace('->', 'to')}, next charge "
        f'{next_charge.isoformat()}). Click Confirm below or reply "yes" to save.',
        [action],
    )


_ResolveExisting = Callable[[ActionPlanArgs, ExistingSubscription, _When], dict[str, Any]]
_EXISTING_SUBSCRIPTION_ACTIONS: dict[str, _ResolveExisting] = {
    "pause_subscription": _pause,
    "resume_subscription": _resume,
    "cancel_subscription": _cancel,
    "delete_subscription": _delete,
    "update_subscription": _update,
}


def _resolve_subscription_action(
    pool: ConnectionPool,
    plan: ActionPlanArgs,
    month: str,
    *,
    history: list[dict[str, str]] | None = None,
    currency: str = "USD",
    user_id: UUID,
) -> dict[str, Any]:
    """Resolve a subscription action plan against the user's stored subscriptions."""
    target = (plan.target_query or plan.counterparty or "").strip()
    workspace_currency = currency.strip().upper()
    today = ledger_today()
    if plan.action_type == "create_subscription":
        return _resolve_create_subscription(
            plan,
            target_raw=target,
            year_hint=_default_year_from_month(month),
            ws_curr=workspace_currency,
            ref_today=today,
        )
    if plan.action_type == "update_subscription" and plan.currency:
        if (candidate := plan.currency.strip().upper()) not in _ISO_CURRENCIES:
            return _unsupported_currency_reply(candidate)
    if _is_wildcard_destructive_target(target, _clean_sub_target(target)):
        noun = _ACTION_VERBS.get(plan.action_type, ("", "modification"))[1]
        return _action_reply(
            f"Bulk {noun} of all subscriptions is not supported. Please specify the exact "
            "subscription name.",
            [],
        )
    found = _find_subscription(
        pool, plan, target, history=history, currency=workspace_currency, user_id=user_id
    )
    if "answer" in found:
        return found
    stored_currency = str(found.get("currency") or workspace_currency).upper()
    for code in (stored_currency, workspace_currency):
        if code not in _ISO_CURRENCIES:
            return _unsupported_currency_reply(code)
    subscription = ExistingSubscription.from_row(found, workspace_currency, today)
    when = _When(today, _default_year_from_month(month))
    return _EXISTING_SUBSCRIPTION_ACTIONS[plan.action_type](plan, subscription, when)

"""Deterministic fixture provider and embedder for bundled synthetic labels and CI."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from ledger.categorize import ALL_CATEGORIES
from ledger.schemas import DraftValues

from .base import VECTOR_DIMENSIONS, ModelError, ModelProvider, Narrative, Tool, ToolCall
from .fields import _clean_currency, _clean_date
from .prompts import _format_month_label
from .recurring import _HEADER_LINE_RE, detect_recurring_metadata
from .sanitizers import _sanitize_draft_payload

_GREETING_RE = re.compile(
    r"^\s*(?:hi+|hey+|hello+|yo+|hola|sup|good\s+(?:morning|afternoon|evening)"
    r"|what'?s\s+(?:good|up)|whats\s+(?:good|up)"
    r"|how\s+are\s+you|how'?s\s+it\s+going|hows\s+it\s+going"
    r"|thanks|thank\s+you|thx|ty|cool|nice|ok|okay|bye|goodbye"
    r"|help|what\s+can\s+you\s+do|who\s+are\s+you)\b[\s?!.,]*$",
    re.IGNORECASE,
)
_CHECKIN_RE = re.compile(
    r"\b(how\s+am\s+i\s+doing|how'?s\s+my\s+(?:budget|month|spending))\b",
    re.IGNORECASE,
)
_GENERAL_ADVICE_RE = re.compile(
    r"\b(50/30/20|emergency\s+fund|zero[- ]based\s+budget|envelope\s+method|compound\s+interest"
    r"|debt\s+snowball|avalanche\s+method)\b"
    r"|^\s*(?:how\s+(?:do\s+i|should\s+i|can\s+i|to)\s+(?:budget|save|cut|reduce|manage|plan)"
    r"|(?:any\s+)?tips\s+(?:for|on|to)\b|best\s+way\s+to\s+(?:budget|save|manage))",
    re.IGNORECASE,
)
_THANKS_RE = re.compile(r"\b(thanks|thank\s+you|thx|ty)\b", re.IGNORECASE)
_HELP_RE = re.compile(r"\b(help|what\s+can\s+you\s+do|who\s+are\s+you)\b", re.IGNORECASE)
_ACK_RE = re.compile(
    r"^\s*(?:cool|nice|ok|okay|bye|goodbye|got\s+it|sounds\s+good)\b", re.IGNORECASE
)
_TOP_EXPENSE_RE = re.compile(
    r"\b(top|biggest|largest|highest|most\s+expensive)\b", re.IGNORECASE
)
_DOC_SEARCH_RE = re.compile(
    r"\b(explain|invoice|document|receipt|evidence|why|charge|what\s+was)\b", re.IGNORECASE
)
_SUBSCRIPTION_READ_RE = re.compile(
    r"\b(?:subscriptions?|recurring(?:\s+(?:charges?|bills?|payments?|expenses?|income|plans?))?"
    r"|renew(?:s|al|als|ing)?|auto[- ]?renew(?:s|al|ing)?|memberships?"
    r"|billing\s+(?:cycles?|days?|dates?|schedules?)"
    r"|active\s+plans?|paused\s+plans?|cancell?ed\s+plans?)\b",
    re.IGNORECASE,
)
_NEXT_RENEWAL_QUERY_RE = re.compile(
    r"\b(?:renews?\s+next|next\s+(?:renewal|charge|bill|subscription)"
    r"|upcoming\s+(?:renewal|charge|subscription)|soonest)\b",
    re.IGNORECASE,
)


def _format_sub_money(amount: object, currency: str | None) -> str:
    code = (currency or "USD").strip().upper()
    try:
        dec = Decimal(str(amount)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return f"{code} {amount}"
    return f"{code} {dec:.2f}"


def _format_subscriptions_reply(question: str, subscriptions_overview: dict) -> str:
    sub_summary = subscriptions_overview.get("summary") or {}
    subs = [
        item for item in (subscriptions_overview.get("subscriptions") or []) if isinstance(item, dict)
    ]
    currency = str(sub_summary.get("currency") or "USD").upper()
    active_count = int(sub_summary.get("active_count", 0))
    paused_count = int(sub_summary.get("paused_count", 0))
    cancelled_count = int(sub_summary.get("cancelled_count", 0))
    monthly_exp = Decimal(str(sub_summary.get("monthly_recurring_expenses", "0.00")))
    annual_exp = Decimal(str(sub_summary.get("annual_recurring_expenses", "0.00")))
    monthly_inc = Decimal(str(sub_summary.get("monthly_recurring_income", "0.00")))
    upcoming_30d = Decimal(str(sub_summary.get("upcoming_30d_total", "0.00")))
    upcoming_count = int(sub_summary.get("upcoming_count", 0))

    if not subs and active_count == 0 and paused_count == 0 and cancelled_count == 0:
        return (
            "You do not have any tracked subscriptions yet. Add one in Subscriptions or type "
            'something like "Add a Netflix subscription $15.99 monthly on the 4th".'
        )

    active_subs = [s for s in subs if str(s.get("status") or "").lower() == "active"]
    active_sorted = sorted(
        active_subs,
        key=lambda item: str(item.get("next_charge_on") or "9999-12-31"),
    )

    if _NEXT_RENEWAL_QUERY_RE.search(question):
        if not active_sorted:
            return (
                f"You have no active subscriptions scheduled to renew "
                f"({paused_count} paused, {cancelled_count} cancelled)."
            )
        nxt = active_sorted[0]
        cp = nxt.get("counterparty") or "Subscription"
        amt_str = _format_sub_money(nxt.get("amount"), nxt.get("currency"))
        cadence = nxt.get("cadence_label") or nxt.get("schedule_summary") or "Recurring"
        next_date = nxt.get("next_charge_on") or "upcoming"
        parts = [
            f"Your next renewal is {cp} ({amt_str}, {cadence}) on {next_date}.",
        ]
        if len(active_sorted) > 1:
            following = [
                f"{item.get('counterparty')} ({_format_sub_money(item.get('amount'), item.get('currency'))}) on {item.get('next_charge_on')}"
                for item in active_sorted[1:4]
            ]
            parts.append("Coming up after that: " + "; ".join(following) + ".")
        if upcoming_count > 0:
            parts.append(
                f"Total due in the next 30 days: {currency} {upcoming_30d:.2f} across "
                f"{upcoming_count} upcoming {'charge' if upcoming_count == 1 else 'charges'}."
            )
        return " ".join(parts)[:4000]

    plan_word = "subscription" if active_count == 1 else "subscriptions"
    parts = [
        f"You have {active_count} active {plan_word} totaling {currency} {monthly_exp:.2f}/month "
        f"({currency} {annual_exp:.2f}/year)."
    ]
    if monthly_inc > 0:
        parts.append(f"Recurring income is {currency} {monthly_inc:.2f}/month.")
    if paused_count > 0 or cancelled_count > 0:
        status_bits = []
        if paused_count > 0:
            status_bits.append(f"{paused_count} paused")
        if cancelled_count > 0:
            status_bits.append(f"{cancelled_count} cancelled")
        parts.append("Other plans: " + ", ".join(status_bits) + ".")
    if upcoming_count > 0:
        parts.append(
            f"Due in the next 30 days: {currency} {upcoming_30d:.2f} "
            f"({upcoming_count} {'charge' if upcoming_count == 1 else 'charges'})."
        )
    if active_sorted:
        nxt = active_sorted[0]
        parts.append(
            f"Next renewal: {nxt.get('counterparty')} on {nxt.get('next_charge_on')}."
        )
    if subs:
        listed = []
        for item in subs[:15]:
            cp = item.get("counterparty") or "Subscription"
            amt_str = _format_sub_money(item.get("amount"), item.get("currency"))
            cadence = item.get("cadence_label") or "Recurring"
            st = str(item.get("status") or "active").lower()
            if st == "active" and item.get("next_charge_on"):
                listed.append(f"{cp}: {amt_str} ({cadence}, next {item['next_charge_on']})")
            else:
                listed.append(f"{cp}: {amt_str} ({cadence}, {st})")
        parts.append("Plans: " + "; ".join(listed) + ".")
    return " ".join(parts)[:4000]


class FixtureProvider(ModelProvider):
    """Deterministic model responses for the bundled synthetic labels and CI."""

    name = "fixture"
    label = "Fixture"

    def __init__(self) -> None:
        super().__init__("fixture")

    def extract(self, text: str, *, categories: Sequence[str] | None = None) -> DraftValues:
        lines: dict[str, str] = {}
        for match in _HEADER_LINE_RE.finditer(text):
            key, value = match.groups()
            key = " ".join(re.split(r"[ _-]+", key.lower().strip()))
            lines[key] = value.strip()
        amount_text = lines.get("amount", lines.get("total", ""))
        amount = re.search(r"\d+(?:[.,]\d{1,2})?", amount_text)
        currency = _clean_currency(lines.get("currency")) or _clean_currency(amount_text)
        issued_raw = lines.get("issued on") or lines.get("invoice date") or lines.get("date")
        paid_raw = lines.get("paid on") or lines.get("payment date") or None
        payload: dict[str, Any] = {
            "amount": amount.group().replace(",", ".") if amount else None,
            "currency": currency,
            "direction": lines.get("direction", "").lower() or None,
            "status": lines.get("status", "").lower() or None,
            "counterparty": lines.get("counterparty")
            or lines.get("vendor")
            or lines.get("customer"),
            "reference": lines.get("reference")
            or lines.get("invoice id")
            or lines.get("invoice number"),
            "issued_on": issued_raw,
            "paid_on": paid_raw,
            "description": lines.get("description"),
            "category": lines.get("category"),
            "evidence": f"Total: {amount_text}" if "total" in lines else f"Amount: {amount_text}",
        }
        ref_iso = _clean_date(paid_raw) or _clean_date(issued_raw)
        ref_date = date.fromisoformat(ref_iso) if ref_iso else None
        payload.update(detect_recurring_metadata(text, reference_date=ref_date))
        try:
            return DraftValues.model_validate(payload)
        except ValidationError:
            try:
                return DraftValues.model_validate(_sanitize_draft_payload(payload))
            except ValidationError:
                raise ModelError("The synthetic fixture does not match the invoice schema.") from None

    def choose_tools(
        self,
        question: str,
        month: str,
        tools: list[Tool],
        *,
        history: list[dict] | None = None,
        period_label: str | None = None,
        categories: Sequence[str] | None = None,
    ) -> list[ToolCall]:
        query = question.lower().strip()
        if _GREETING_RE.match(query) or _GENERAL_ADVICE_RE.search(query):
            return []
        if _CHECKIN_RE.search(query):
            return [ToolCall("summarize_ledger", {"category": None, "month": month})]

        if "?" not in question:
            from ledger.actions import parse_subscription_command

            sub_cmd = parse_subscription_command(question, month=month)
            if sub_cmd is not None:
                return [ToolCall("propose_ledger_action", sub_cmd)]

        calls = []
        if re.search(
            r"\b(spend|spent|spending|totals?|received|income|expenses?|month|balances?|open"
            r"|unpaid|bills?|ledger|top|biggest|largest|summary|overview|net|cash|budget"
            r"|breakdown|doing|history|all[- ]time|overall|costs?|altogether|yearly)\b",
            query,
        ):
            known = sorted((*ALL_CATEGORIES, "subscriptions", "subscription"), key=len, reverse=True)
            matched_cat = next(
                (name for name in known if re.search(rf"\b(?:on|for)\s+{re.escape(name)}\b", query)),
                None,
            )
            category = "software" if matched_cat in {"subscriptions", "subscription"} else matched_cat
            calls.append(ToolCall("summarize_ledger", {"category": category, "month": month}))

        wants_doc_search = bool(_DOC_SEARCH_RE.search(query))
        if wants_doc_search:
            calls.append(ToolCall("search_documents", {"query": question}))

        if _SUBSCRIPTION_READ_RE.search(query) and len(calls) < 2:
            sub_status: str | None = None
            if re.search(r"\bpaused\b", query):
                sub_status = "paused"
            elif re.search(r"\bcancell?ed\b", query):
                sub_status = "cancelled"
            elif re.search(r"\bactive\b", query) or _NEXT_RENEWAL_QUERY_RE.search(query):
                sub_status = "active"
            calls.append(ToolCall("list_subscriptions", {"status": sub_status, "query": None}))

        if not calls:
            calls.append(ToolCall("search_documents", {"query": question}))
        return calls

    def answer(
        self,
        question: str,
        passages: list[dict],
        has_summary: bool,
        *,
        history: list[dict] | None = None,
        period_label: str | None = None,
        summary: dict | None = None,
        subscriptions_overview: dict | None = None,
    ) -> Narrative:
        if not passages:
            return self.converse(
                question,
                history=history,
                summary=summary,
                period_label=period_label,
                subscriptions_overview=subscriptions_overview,
            )
        return Narrative(answer=passages[0]["excerpt"], citations=[passages[0]["number"]])

    def converse(
        self,
        question: str,
        *,
        history: list[dict] | None = None,
        summary: dict | None = None,
        period_label: str | None = None,
        context_snapshot: dict | None = None,
        all_time_snapshot: dict | None = None,
        is_casual: bool = False,
        subscriptions_overview: dict | None = None,
    ) -> Narrative:
        if subscriptions_overview is not None and (
            summary is None
            or _NEXT_RENEWAL_QUERY_RE.search(question)
            or re.search(
                r"\b(?:active|paused|cancell?ed|per\s+month|per\s+year|monthly|annual(?:ly)?|yearly|recurring)\b",
                question,
                re.IGNORECASE,
            )
        ):
            return Narrative(
                answer=_format_subscriptions_reply(question, subscriptions_overview),
                citations=[],
            )
        label = (
            period_label
            or (summary.get("range_label") if summary else None)
            or (_format_month_label(summary.get("month")) if summary else None)
            or "this period"
        )
        if summary is None:
            lowered = question.strip().lower()
            if _THANKS_RE.search(question):
                return Narrative(
                    answer=(
                        "You're welcome! Ask anytime if you want to check your spending, "
                        "budgets, or receipts."
                    ),
                    citations=[],
                )
            if _HELP_RE.search(question):
                return Narrative(
                    answer=(
                        "I can summarize your income, expenses, open bills, and category budgets "
                        "for any month, date range, or across all time, or search your uploaded "
                        "receipts and invoices."
                    ),
                    citations=[],
                )
            if "50/30/20" in lowered:
                return Narrative(
                    answer=(
                        "The 50/30/20 rule splits after-tax income into 50% for needs (housing, "
                        "groceries, utilities, transport), 30% for wants (dining, shopping, "
                        "entertainment), and 20% for savings or paying down debt."
                    ),
                    citations=[],
                )
            if _GENERAL_ADVICE_RE.search(question):
                return Narrative(
                    answer=(
                        "A practical way to budget better is to set monthly category limits for "
                        "variable spending like groceries, dining, and fuel, review open bills "
                        "regularly, and check how your actual spending tracks each month."
                    ),
                    citations=[],
                )
            if _ACK_RE.match(lowered):
                return Narrative(
                    answer="Sounds good. Ask anytime when you want to check your budget or receipts.",
                    citations=[],
                )
            if is_casual or _GREETING_RE.match(lowered):
                return Narrative(
                    answer=(
                        "Hey! Doing well. Ask anytime if you want to check your spending, "
                        "review your category budgets, or look up a receipt."
                    ),
                    citations=[],
                )
            return Narrative(
                answer=(
                    "I couldn't find a matching source in your uploaded documents. "
                    "Try a vendor name, an invoice reference, or ask about your period totals."
                ),
                citations=[],
            )

        currency = summary.get("currency", "USD")
        income = Decimal(str(summary.get("income", "0.00")))
        expenses = Decimal(str(summary.get("expenses", "0.00")))
        open_income = Decimal(str(summary.get("open_income", "0.00")))
        open_expenses = Decimal(str(summary.get("open_expenses", "0.00")))
        entries = [item for item in (summary.get("entries") or []) if isinstance(item, dict)]
        count = len(entries)
        entry_word = "entry" if count == 1 else "entries"
        net = income - expenses

        has_activity = bool(entries) or any(
            value > 0 for value in (income, expenses, open_income, open_expenses)
        )
        if not has_activity:
            if _THANKS_RE.search(question):
                return Narrative(
                    answer=(
                        f"You're welcome. {label} does not have any approved entries yet; "
                        "ask anytime if you want to check another period or search your documents."
                    ),
                    citations=[],
                )
            if _HELP_RE.search(question):
                return Narrative(
                    answer=(
                        f"I can check your income, expenses, open balances, and top vendors for any "
                        f"month or across all time, or search your uploaded documents. Right now "
                        f"{label} has 0 approved entries ({currency} 0.00 income, "
                        f"{currency} 0.00 expenses)."
                    ),
                    citations=[],
                )
            if _GREETING_RE.match(question.strip()):
                return Narrative(
                    answer=(
                        f"Hey! {label} has 0 approved entries so far "
                        f"({currency} 0.00 income, {currency} 0.00 expenses). Upload a receipt, add "
                        f"an entry, or ask about another month when ready."
                    ),
                    citations=[],
                )
            return Narrative(
                answer=(
                    f"There are no approved entries for {label} yet "
                    f"({currency} 0.00 in expenses and {currency} 0.00 in income). "
                    "Try another month or approve pending documents to see numbers here."
                ),
                citations=[],
            )

        def _entry_base_amount(item: dict) -> Decimal:
            raw_val = item.get("base_amount")
            if raw_val is None:
                raw_val = item.get("amount", "0")
            return Decimal(str(raw_val))

        largest_expense = max(
            (item for item in entries if item.get("direction") == "expense"),
            key=_entry_base_amount,
            default=None,
        )
        largest_entry = max(
            entries,
            key=_entry_base_amount,
            default=None,
        )

        open_note = ""
        if open_expenses > 0 and open_income > 0:
            open_note = (
                f" You also have {currency} {open_expenses:.2f} in open expenses "
                f"and {currency} {open_income:.2f} in open income."
            )
        elif open_expenses > 0:
            open_note = f" You also have {currency} {open_expenses:.2f} in open expenses."
        elif open_income > 0:
            open_note = f" You also have {currency} {open_income:.2f} in open income."

        is_all_time = bool(summary.get("all_time"))
        monthly_breakdown = [
            item for item in (summary.get("monthly_breakdown") or []) if isinstance(item, dict)
        ]
        if is_all_time or monthly_breakdown:
            parts = [
                f"For {label}, total paid expenses are {currency} {expenses:.2f} "
                f"and paid income is {currency} {income:.2f} across {count} approved {entry_word}."
            ]
            if open_note:
                parts[0] += open_note
            if monthly_breakdown:
                month_lines = []
                for bucket in monthly_breakdown:
                    b_label = bucket.get("label") or bucket.get("month") or ""
                    b_exp = Decimal(str(bucket.get("expenses", "0.00")))
                    b_inc = Decimal(str(bucket.get("income", "0.00")))
                    b_open_exp = Decimal(str(bucket.get("open_expenses", "0.00")))
                    b_open_inc = Decimal(str(bucket.get("open_income", "0.00")))
                    if b_exp > 0 and b_inc == 0 and b_open_exp == 0 and b_open_inc == 0:
                        month_lines.append(f"{b_label}: {currency} {b_exp:.2f}")
                    elif b_inc > 0 and b_exp == 0 and b_open_exp == 0 and b_open_inc == 0:
                        month_lines.append(f"{b_label}: {currency} {b_inc:.2f} income")
                    else:
                        month_lines.append(
                            f"{b_label}: {currency} {b_exp:.2f} expenses, "
                            f"{currency} {b_inc:.2f} income"
                        )
                parts.append("Monthly breakdown: " + "; ".join(month_lines) + ".")
            if entries:
                tx_lines = []
                for item in entries[:40]:
                    tx_date = item.get("paid_on") or item.get("issued_on") or "unknown date"
                    vendor = item.get("counterparty") or "Unknown"
                    tx_amt = _entry_base_amount(item)
                    tx_lines.append(f"{tx_date}: {vendor} ({currency} {tx_amt:.2f})")
                parts.append("Transactions: " + "; ".join(tx_lines) + ".")
            return Narrative(answer=" ".join(parts)[:4000], citations=[])

        highlight = ""
        featured = largest_expense or largest_entry
        if featured is not None:
            featured_amount = _entry_base_amount(featured)
            featured_kind = "largest expense" if featured is largest_expense else "largest entry"
            highlight = (
                f" Your {featured_kind} is {featured.get('counterparty')} "
                f"at {currency} {featured_amount:.2f}."
            )

        if _THANKS_RE.search(question):
            return Narrative(
                answer=(
                    f"Happy to help! For {label}, you're at {currency} {income:.2f} in income "
                    f"and {currency} {expenses:.2f} in expenses across {count} approved {entry_word}. "
                    "Let me know if you want to look into any specific vendor or receipt."
                ),
                citations=[],
            )
        if _HELP_RE.search(question):
            return Narrative(
                answer=(
                    f"I can break down your income, expenses, open invoices, and top vendors for "
                    f"any period, or search your uploaded documents. Right now {label} shows "
                    f"{currency} {income:.2f} in income and {currency} {expenses:.2f} in expenses "
                    f"across {count} approved {entry_word}.{highlight}"
                ),
                citations=[],
            )
        if _GREETING_RE.match(question.strip()) or _CHECKIN_RE.search(question):
            return Narrative(
                answer=(
                    f"Here's your {label} snapshot: {currency} {income:.2f} in income, "
                    f"{currency} {expenses:.2f} in expenses (net {currency} {net:.2f}) across "
                    f"{count} approved {entry_word}.{highlight}{open_note} "
                    "Ask about any category, vendor, or receipt if you'd like to dig in."
                ),
                citations=[],
            )
        if _TOP_EXPENSE_RE.search(question) and largest_expense is not None:
            top_amt = _entry_base_amount(largest_expense)
            cat = largest_expense.get("category") or "uncategorized"
            return Narrative(
                answer=(
                    f"For {label}, your largest expense is {largest_expense.get('counterparty')} "
                    f"at {currency} {top_amt:.2f} ({cat}). Total paid expenses are "
                    f"{currency} {expenses:.2f} across {count} approved {entry_word}.{open_note}"
                ),
                citations=[],
            )

        count_phrase = f" across {count} approved {entry_word}" if count else ""
        return Narrative(
            answer=(
                f"For {label}, you have {currency} {income:.2f} in paid income and "
                f"{currency} {expenses:.2f} in paid expenses (net {currency} {net:.2f})"
                f"{count_phrase}.{highlight}{open_note}"
            ),
            citations=[],
        )


class FixtureEmbedder:
    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            content = re.sub(r"^(?:title:[^|]*\|\s*text:|task:[^|]*\|\s*query:)\s*", "", text)
            vector = [0.0] * VECTOR_DIMENSIONS
            for word in re.findall(r"\w+", content.casefold()):
                position = int.from_bytes(
                    hashlib.blake2s(word.encode(), digest_size=4).digest()
                ) % len(vector)
                vector[position] += 1.0
            if not any(vector):
                vector[0] = 1.0
            vectors.append(vector)
        return vectors

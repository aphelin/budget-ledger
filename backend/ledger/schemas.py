"""Validated ledger values and API requests."""

import re
from datetime import date, datetime, timedelta, timezone, tzinfo
from decimal import Decimal
from typing import Annotated, Literal, TypedDict
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from ledger.fx import is_supported_currency, quantize_money, supported_currencies_text

_MIN_LEDGER_DATE = date(1900, 1, 1)
_MAX_LEDGER_DATE = date(2100, 12, 31)

# Billing, default periods and relative dates all roll over at midnight in this zone. UTC is
# the default because the Compose API container already ran on UTC, so existing installs keep
# their rollover time until LEDGER_TIMEZONE names the user's own IANA zone.
_ledger_zone: tzinfo = timezone.utc


def configure_ledger_timezone(name: str) -> None:
    """Set the IANA zone whose calendar date the ledger treats as today."""
    global _ledger_zone
    _ledger_zone = timezone.utc if name.strip().upper() == "UTC" else ZoneInfo(name.strip())


def ledger_timezone() -> str:
    """Return the configured ledger timezone name."""
    return getattr(_ledger_zone, "key", "UTC")


def ledger_today() -> date:
    """Return today's date in the ledger timezone; use this instead of ``date.today()``."""
    return datetime.now(_ledger_zone).date()


# Entries, subscriptions and budgets store amounts as numeric(11, 2).
MAX_STORED_MONEY = Decimal("999999999.99")


def stored_money(amount: Decimal, currency: str) -> Decimal:
    """Round ``amount`` half-up to ``currency``'s minor unit and check it can be stored."""
    rounded = quantize_money(amount, currency)
    if rounded <= 0:
        raise ValueError(f"The amount rounds to zero in {currency}.")
    if rounded > MAX_STORED_MONEY:
        raise ValueError(
            f"The amount rounds to {rounded} {currency}, above the largest storable amount."
        )
    return rounded


def _reject_nul_bytes(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Text fields must not contain NUL characters.")
    return value


def _validate_supported_currency(value: str) -> str:
    if not is_supported_currency(value):
        raise ValueError(
            f"Unsupported currency: {value}. Supported currencies: {supported_currencies_text()}."
        )
    return value


def _validate_ledger_date(value: date, field_name: str = "date") -> date:
    if value < _MIN_LEDGER_DATE or value > _MAX_LEDGER_DATE:
        raise ValueError(
            f"{field_name} must be between {_MIN_LEDGER_DATE.isoformat()} and {_MAX_LEDGER_DATE.isoformat()}."
        )
    return value


Money = Annotated[Decimal, Field(gt=0, max_digits=11, decimal_places=2)]
ShortText = Annotated[str, Field(min_length=1, max_length=160), AfterValidator(_reject_nul_bytes)]
Description = Annotated[
    str, Field(min_length=1, max_length=1_000), AfterValidator(_reject_nul_bytes)
]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
SupportedCurrency = Annotated[
    str, Field(pattern=r"^[A-Z]{3}$"), AfterValidator(_validate_supported_currency)
]
SafeIdText = Annotated[str, Field(min_length=1, max_length=64), AfterValidator(_reject_nul_bytes)]
SafeIconText = Annotated[str, Field(min_length=1, max_length=40), AfterValidator(_reject_nul_bytes)]
CadenceUnit = Literal["day", "week", "month", "year"]
SubscriptionStatus = Literal["active", "paused", "cancelled"]
CadenceInterval = Annotated[int, Field(ge=1, le=366)]
BillingDay = Annotated[int, Field(ge=1, le=31)]
BillingMonth = Annotated[int, Field(ge=1, le=12)]
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


def _blank_to_none(value: object) -> object:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned if cleaned else None
    return value


def _normalize_optional_currency(value: object) -> object:
    cleaned = _blank_to_none(value)
    if isinstance(cleaned, str):
        return cleaned.upper()
    return cleaned


class SourcePage(BaseModel):
    label: str
    text: str


class DraftValues(BaseModel):
    """Entry values as extracted or typed in, which may still be incomplete."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    direction: Literal["income", "expense"] | None = None
    status: Literal["paid", "open"] | None = None
    counterparty: ShortText | None = None
    reference: ShortText | None = None
    description: Description | None = None
    category: ShortText | None = None
    amount: Money | None = None
    currency: Currency | None = None
    issued_on: date | None = None
    paid_on: date | None = None
    evidence: Description | None = None
    is_recurring: bool = False
    cadence_unit: CadenceUnit | None = None
    cadence_interval: CadenceInterval | None = None
    billing_day: BillingDay | None = None
    billing_month: BillingMonth | None = None

    def confirmed(self, default_currency: str = "USD") -> "ConfirmedEntry":
        """Validate a complete entry, resolving the currency, category and billing anchors."""
        currency = (self.currency or default_currency or "").strip().upper()
        missing = [field for field in _REQUIRED_ENTRY_FIELDS if getattr(self, field) is None]
        if not currency:
            missing.append("currency")
        if missing:
            raise ValueError("Complete these fields before approval: " + ", ".join(missing))
        if not _CURRENCY_RE.fullmatch(currency):
            raise ValueError("Use a valid 3-letter ISO currency code.")
        _validate_supported_currency(currency)
        if self.status == "paid" and self.paid_on is None:
            raise ValueError("Enter the payment date for a paid entry.")
        if self.status == "open" and self.paid_on is not None:
            raise ValueError("Remove the payment date for an open entry.")
        entry = ConfirmedEntry.model_validate(
            self.model_dump() | {"currency": currency, "category": str(self.category).lower()}
        )
        _validate_ledger_date(entry.issued_on, "issued_on")
        if entry.paid_on is not None:
            _validate_ledger_date(entry.paid_on, "paid_on")
        return entry.model_copy(
            update={
                "amount": stored_money(entry.amount, currency),
                **_billing_anchors(entry),
            }
        )


_REQUIRED_ENTRY_FIELDS = (
    "direction",
    "status",
    "counterparty",
    "description",
    "category",
    "amount",
    "issued_on",
)


class ConfirmedEntry(BaseModel):
    """A complete entry that may be written to the ledger; build it with ``confirmed``."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    direction: Literal["income", "expense"]
    status: Literal["paid", "open"]
    counterparty: ShortText
    reference: ShortText | None = None
    description: Description
    category: ShortText
    amount: Money
    currency: Currency
    issued_on: date
    paid_on: date | None = None
    evidence: Description | None = None
    is_recurring: bool = False
    cadence_unit: CadenceUnit | None = None
    cadence_interval: CadenceInterval | None = None
    billing_day: BillingDay | None = None
    billing_month: BillingMonth | None = None

    @property
    def charged_on(self) -> date:
        """The date the charge counts on: when it was paid, or else when it was issued."""
        return self.paid_on or self.issued_on


def _billing_anchors(entry: ConfirmedEntry) -> dict[str, object]:
    """Fill in a recurring entry's cadence, anchoring billing on the date it was charged."""
    if not entry.is_recurring:
        return dict.fromkeys(("cadence_unit", "cadence_interval", "billing_day", "billing_month"))
    unit: CadenceUnit = entry.cadence_unit or "month"
    billing_day = entry.billing_day or entry.charged_on.day
    billing_month = entry.billing_month or entry.charged_on.month
    return {
        "cadence_unit": unit,
        "cadence_interval": entry.cadence_interval or 1,
        "billing_day": billing_day if unit in ("month", "year") else None,
        "billing_month": billing_month if unit == "year" else None,
    }


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    draft: DraftValues | None = None

    @model_validator(mode="after")
    def check_decision(self) -> "ReviewRequest":
        if self.decision == "approve" and self.draft is None:
            raise ValueError("Provide the corrected draft to approve this document.")
        if self.decision == "reject" and self.draft is not None:
            raise ValueError("Send a null draft when rejecting this document.")
        return self


class Document(BaseModel):
    id: UUID
    filename: str
    status: Literal["pending", "approved", "rejected"]
    created_at: datetime
    draft: DraftValues | None
    source: SourcePage | None


class DocumentList(BaseModel):
    documents: list[Document]


class Entry(ConfirmedEntry):
    id: UUID
    document_id: UUID
    base_amount: Decimal | None = None
    base_currency: Currency | None = None
    fx_rate: Decimal | None = None
    subscription_id: UUID | None = None
    billing_period_date: date | None = None
    cadence_label: str | None = None


class SubscriptionCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    counterparty: ShortText
    description: Description | None = None
    category: ShortText | None = None
    direction: Literal["income", "expense"] = "expense"
    amount: Money
    currency: SupportedCurrency | None = None
    cadence_unit: CadenceUnit = "month"
    cadence_interval: CadenceInterval = 1
    billing_day: BillingDay | None = None
    billing_month: BillingMonth | None = None
    start_on: date | None = None
    next_charge_on: date | None = None
    end_on: date | None = None
    source_document_id: UUID | None = None
    notes: Description | None = None

    @field_validator("description", "category", "notes", mode="before")
    @classmethod
    def clean_optional_text(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("currency", mode="before")
    @classmethod
    def clean_currency(cls, value: object) -> object:
        return _normalize_optional_currency(value)

    @field_validator("amount", mode="after")
    @classmethod
    def quantize_amount(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.01"))

    @model_validator(mode="after")
    def check_dates(self) -> "SubscriptionCreate":
        if self.start_on is not None:
            _validate_ledger_date(self.start_on, "start_on")
        if self.next_charge_on is not None:
            _validate_ledger_date(self.next_charge_on, "next_charge_on")
        if self.end_on is not None:
            _validate_ledger_date(self.end_on, "end_on")
        if (
            self.start_on is not None
            and self.end_on is not None
            and self.end_on < self.start_on
        ):
            raise ValueError("end_on must be on or after start_on.")
        if (
            self.start_on is not None
            and self.next_charge_on is not None
            and self.next_charge_on < self.start_on
        ):
            raise ValueError("next_charge_on must be on or after start_on.")
        if (
            self.end_on is not None
            and self.next_charge_on is not None
            and self.next_charge_on > self.end_on
        ):
            raise ValueError("next_charge_on must be on or before end_on.")
        return self


class SubscriptionUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    counterparty: ShortText | None = None
    description: Description | None = None
    category: ShortText | None = None
    direction: Literal["income", "expense"] | None = None
    status: SubscriptionStatus | None = None
    amount: Money | None = None
    currency: SupportedCurrency | None = None
    cadence_unit: CadenceUnit | None = None
    cadence_interval: CadenceInterval | None = None
    billing_day: BillingDay | None = None
    billing_month: BillingMonth | None = None
    next_charge_on: date | None = None
    end_on: date | None = None
    clear_end_on: bool = False
    notes: Description | None = None

    @field_validator("description", "category", "notes", mode="before")
    @classmethod
    def clean_optional_text(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("currency", mode="before")
    @classmethod
    def clean_currency(cls, value: object) -> object:
        return _normalize_optional_currency(value)

    @field_validator("amount", mode="after")
    @classmethod
    def quantize_amount(cls, value: Decimal | None) -> Decimal | None:
        return value.quantize(Decimal("0.01")) if value is not None else None

    @model_validator(mode="after")
    def check_dates(self) -> "SubscriptionUpdate":
        if self.next_charge_on is not None:
            _validate_ledger_date(self.next_charge_on, "next_charge_on")
        if self.end_on is not None:
            _validate_ledger_date(self.end_on, "end_on")
        if (
            not self.clear_end_on
            and self.end_on is not None
            and self.next_charge_on is not None
            and self.next_charge_on > self.end_on
        ):
            raise ValueError("next_charge_on must be on or before end_on.")
        return self


class Subscription(BaseModel):
    id: UUID
    source_document_id: UUID | None = None
    direction: Literal["income", "expense"]
    status: SubscriptionStatus
    counterparty: str
    description: str
    category: str
    amount: Decimal
    currency: Currency
    base_amount: Decimal
    base_currency: Currency
    fx_rate: Decimal
    monthly_equivalent: Decimal
    cadence_unit: CadenceUnit
    cadence_interval: int
    cadence_label: str
    schedule_summary: str
    billing_day: int | None = None
    billing_month: int | None = None
    start_on: date
    next_charge_on: date
    last_charged_on: date | None = None
    end_on: date | None = None
    paused_at: datetime | None = None
    cancelled_at: datetime | None = None
    notes: str | None = None
    charge_count: int = 0
    created_at: datetime
    updated_at: datetime


class SubscriptionSummary(BaseModel):
    currency: str
    active_count: int = 0
    paused_count: int = 0
    cancelled_count: int = 0
    monthly_recurring_expenses: Decimal = Decimal("0.00")
    monthly_recurring_income: Decimal = Decimal("0.00")
    annual_recurring_expenses: Decimal = Decimal("0.00")
    upcoming_30d_total: Decimal = Decimal("0.00")
    upcoming_count: int = 0


class SubscriptionListResponse(BaseModel):
    summary: SubscriptionSummary
    subscriptions: list[Subscription]


class SubscriptionMaterializeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: date | None = None

    @field_validator("as_of")
    @classmethod
    def validate_as_of(cls, value: date | None) -> date | None:
        if value is None:
            return None
        _validate_ledger_date(value, "as_of")
        max_as_of = min(_MAX_LEDGER_DATE, ledger_today() + timedelta(days=1))
        if value > max_as_of:
            raise ValueError(
                f"as_of cannot be later than {max_as_of.isoformat()}."
            )
        return value


class MonthlyTotal(BaseModel):
    month: str
    label: str
    income: Decimal
    expenses: Decimal
    open_income: Decimal
    open_expenses: Decimal
    count: int


class CategoryTotal(BaseModel):
    category: str
    income: Decimal
    expenses: Decimal
    open_income: Decimal
    open_expenses: Decimal
    count: int


class Overview(BaseModel):
    month: str
    start_date: date | None = None
    end_date: date | None = None
    range_label: str | None = None
    currency: str
    income: Decimal
    expenses: Decimal
    open_income: Decimal
    open_expenses: Decimal
    entries: list[Entry]
    monthly_breakdown: list[MonthlyTotal] = Field(default_factory=list)
    category_breakdown: list[CategoryTotal] = Field(default_factory=list)
    all_time: bool = False


# The JSON forms of Entry and Overview that the summary queries return, from
# model_dump(mode="json"): money, dates and ids are strings.
class EntryJson(TypedDict):
    id: str
    document_id: str
    direction: Literal["income", "expense"]
    status: Literal["paid", "open"]
    counterparty: str
    reference: str | None
    description: str
    category: str
    amount: str
    currency: str
    issued_on: str
    paid_on: str | None
    evidence: str | None
    is_recurring: bool
    cadence_unit: CadenceUnit | None
    cadence_interval: int | None
    billing_day: int | None
    billing_month: int | None
    base_amount: str | None
    base_currency: str | None
    fx_rate: str | None
    subscription_id: str | None
    billing_period_date: str | None
    cadence_label: str | None


class TotalsJson(TypedDict):
    income: str
    expenses: str
    open_income: str
    open_expenses: str


class MonthlyTotalJson(TotalsJson):
    month: str
    label: str
    count: int


class CategoryTotalJson(TotalsJson):
    category: str
    count: int


class OverviewJson(TotalsJson):
    month: str
    start_date: str | None
    end_date: str | None
    range_label: str | None
    currency: str
    entries: list[EntryJson]
    monthly_breakdown: list[MonthlyTotalJson]
    category_breakdown: list[CategoryTotalJson]
    all_time: bool


Month = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


class ChatTurn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    role: Literal["user", "assistant"]
    content: Annotated[
        str, Field(min_length=1, max_length=4_000), AfterValidator(_reject_nul_bytes)
    ]


class AskRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: Annotated[
        str, Field(min_length=1, max_length=1_500), AfterValidator(_reject_nul_bytes)
    ]
    month: Month
    start_date: date | None = None
    end_date: date | None = None
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)

    @field_validator("month")
    @classmethod
    def month_exists(cls, month: str) -> str:
        parsed = date.fromisoformat(f"{month}-01")
        _validate_ledger_date(parsed, "month")
        return month

    @model_validator(mode="after")
    def check_date_range(self) -> "AskRequest":
        if (self.start_date is None) != (self.end_date is None):
            raise ValueError("Provide both start_date and end_date.")
        if self.start_date is not None and self.end_date is not None:
            _validate_ledger_date(self.start_date, "start_date")
            _validate_ledger_date(self.end_date, "end_date")
            if self.start_date > self.end_date:
                raise ValueError("start_date must be on or before end_date.")
        return self


class WorkspaceMeta(BaseModel):
    currency: str
    provider: str
    model: str
    recorded_months: list[str]
    total_entries: int
    total_documents: int
    cerebras_tokens_used: int | None = None
    cerebras_token_limit: int | None = None
    today: date = Field(default_factory=ledger_today)
    timezone: str = Field(default_factory=ledger_timezone)


class Citation(BaseModel):
    document_id: UUID
    filename: str
    label: str
    excerpt: str


class ProposedAction(BaseModel):
    action_type: Literal[
        "mark_paid",
        "mark_open",
        "update_entry",
        "delete_entry",
        "create_entry",
        "set_budget",
        "create_subscription",
        "update_subscription",
        "cancel_subscription",
        "pause_subscription",
        "resume_subscription",
        "delete_subscription",
    ]
    label: str
    change_summary: str = ""
    entry_id: UUID | None = None
    document_id: UUID | None = None
    counterparty: str | None = None
    reference: str | None = None
    amount: Decimal | None = None
    currency: str | None = None
    base_amount: Decimal | None = None
    base_currency: str | None = None
    category: str | None = None
    direction: Literal["income", "expense"] | None = None
    status: Literal["paid", "open"] | None = None
    issued_on: date | None = None
    paid_on: date | None = None
    description: str | None = None
    evidence: str | None = None
    monthly_limit: Decimal | None = None
    subscription_id: UUID | None = None
    subscription_status: SubscriptionStatus | None = None
    cadence_unit: CadenceUnit | None = None
    cadence_interval: int | None = None
    cadence_label: str | None = None
    schedule_summary: str | None = None
    billing_day: int | None = None
    billing_month: int | None = None
    start_on: date | None = None
    next_charge_on: date | None = None
    previous_cadence_label: str | None = None
    previous_amount: Decimal | None = None
    monthly_equivalent: Decimal | None = None


# The Copilot path that produced an answer; ledger.ask documents each one.
AnswerRoute = Literal[
    "casual",
    "parser_action",
    "model_action",
    "model_tools",
    "parser_fallback",
    "heuristic_tools",
]


class Answer(BaseModel):
    answer: str
    citations: list[Citation]
    summary: Overview | None
    proposed_actions: list[ProposedAction] = Field(default_factory=list)
    subscriptions_overview: SubscriptionListResponse | None = None
    route: AnswerRoute | None = None


class CategoryBudget(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    category: ShortText
    monthly_limit: Money

    @field_validator("category")
    @classmethod
    def normalize_category(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("Category must not be blank.")
        return cleaned


class BudgetList(BaseModel):
    currency: str
    budgets: list[CategoryBudget]


class BudgetUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    budgets: list[CategoryBudget] = Field(max_length=40)


class CategorySubItem(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    id: SafeIdText
    label: SafeIdText

    @field_validator("id")
    @classmethod
    def normalize_id(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("Category ID must not be blank.")
        return cleaned


class CategoryMainItem(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    id: SafeIdText
    label: SafeIdText
    group: Literal["expense", "income"]
    tone: Annotated[str, Field(pattern=r"^cat-tone-[a-z-]+$")]
    icon: SafeIconText
    subcategories: list[CategorySubItem] = Field(default_factory=list, max_length=32)

    @field_validator("id")
    @classmethod
    def normalize_id(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("Category ID must not be blank.")
        return cleaned


class CategoryTaxonomyUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    categories: list[CategoryMainItem] = Field(min_length=1, max_length=32)


class CategoryTaxonomyResponse(BaseModel):
    categories: list[CategoryMainItem]
    is_custom: bool


class AuthUser(BaseModel):
    id: UUID
    email: str
    name: str
    is_guest: bool


class AuthStatus(BaseModel):
    authenticated: bool
    auto_demo: bool
    user: AuthUser | None = None
    demo_documents: int = 0
    base_currency: str


class SignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=120), AfterValidator(_reject_nul_bytes)]
    email: Annotated[str, Field(min_length=3, max_length=254), AfterValidator(_reject_nul_bytes)]
    password: Annotated[str, Field(min_length=8, max_length=200), AfterValidator(_reject_nul_bytes)]

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Enter your name.")
        return cleaned

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not _EMAIL_RE.fullmatch(cleaned):
            raise ValueError("Enter a valid email address.")
        return cleaned

    @field_validator("password")
    @classmethod
    def check_password(cls, value: str) -> str:
        if not value.strip() or len(value.strip()) < 8:
            raise ValueError("Password must contain at least 8 non-whitespace characters.")
        return value


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Annotated[str, Field(min_length=3, max_length=254), AfterValidator(_reject_nul_bytes)]
    password: Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_reject_nul_bytes)]

    @field_validator("email")
    @classmethod
    def clean_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not _EMAIL_RE.fullmatch(cleaned):
            raise ValueError("Enter a valid email address.")
        return cleaned

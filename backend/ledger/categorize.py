"""Canonical ledger categories and deterministic auto-categorization."""

import re
from collections.abc import Iterable

EXPENSE_CATEGORIES: tuple[str, ...] = (
    "groceries",
    "fuel",
    "dining",
    "transport",
    "housing",
    "utilities",
    "health",
    "shopping",
    "entertainment",
    "software",
    "hosting",
    "design",
    "travel",
    "education",
    "supplies",
    "services",
    "hardware",
    "operations",
)

INCOME_CATEGORIES: tuple[str, ...] = (
    "salary",
    "revenue",
    "freelance",
    "refund",
    "income",
)

# Additional subcategory IDs from frontend DEFAULT_CATEGORY_TAXONOMY (49 total with CANONICAL_CATEGORIES).
UI_EXPENSE_SUBCATEGORIES: tuple[str, ...] = (
    "takeout",
    "bakery",
    "drinks",
    "internet",
    "maintenance",
    "home_insurance",
    "parking",
    "vehicle_service",
    "auto_insurance",
    "pharmacy",
    "fitness",
    "dental_vision",
    "wellness",
    "clothing",
    "home_goods",
    "gifts",
    "personal_care",
    "pets",
    "ai_apis",
    "domains",
    "streaming",
    "events",
    "hobbies",
    "taxes_fees",
    "marketing",
)

UI_INCOME_SUBCATEGORIES: tuple[str, ...] = (
    "dividends",
)

UI_SUBCATEGORIES: tuple[str, ...] = UI_EXPENSE_SUBCATEGORIES + UI_INCOME_SUBCATEGORIES

CANONICAL_CATEGORIES: tuple[str, ...] = EXPENSE_CATEGORIES + INCOME_CATEGORIES
ALL_CATEGORIES: tuple[str, ...] = CANONICAL_CATEGORIES + UI_SUBCATEGORIES

_CANONICAL_SET = frozenset(ALL_CATEGORIES)


# Category IDs are slugs (the frontend's slugifyCategoryId). User-saved IDs are rendered into
# system prompts, so anything else, such as text that imitates a prompt delimiter, is dropped,
# and the list is capped to keep prompts small.
_CATEGORY_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
MAX_PROMPT_CATEGORIES = 120


def prompt_category_ids(ids: Iterable[str]) -> tuple[str, ...]:
    """Return the distinct slug-shaped IDs in ``ids``, at most ``MAX_PROMPT_CATEGORIES``."""
    safe = dict.fromkeys(
        cleaned
        for raw in ids
        if isinstance(raw, str) and _CATEGORY_ID_RE.fullmatch(cleaned := raw.strip().lower())
    )
    return tuple(safe)[:MAX_PROMPT_CATEGORIES]


def taxonomy_category_ids(taxonomy: list[dict] | None) -> tuple[str, ...]:
    """Return the category IDs of a saved user taxonomy, or the built-in IDs when none is saved.

    ``taxonomy`` is the list stored in ``user_categories.taxonomy``: main items with an ``id``
    and optional ``subcategories`` that carry their own ``id``.
    """
    raw_ids = [
        node.get("id")
        for item in taxonomy or []
        if isinstance(item, dict)
        for node in (item, *(item.get("subcategories") or []))
        if isinstance(node, dict)
    ]
    return prompt_category_ids(raw_ids) or ALL_CATEGORIES


_EMPTY_SENTINELS = frozenset({"none", "null", "n/a", "na", "unknown"})

_GENERIC_CATEGORIES = frozenset(
    {
        "general",
        "other",
        "misc",
        "miscellaneous",
        "expense",
        "expenses",
        "payment",
        "purchase",
        "uncategorized",
    }
    | _EMPTY_SENTINELS
)

_CATEGORY_SYNONYMS: dict[str, str] = {
    # Fuel
    "gas": "fuel",
    "gasoline": "fuel",
    "petrol": "fuel",
    "petroleum": "fuel",
    "diesel": "fuel",
    "fueling": "fuel",
    "gas station": "fuel",
    "fuel station": "fuel",
    "petrol station": "fuel",
    "auto fuel": "fuel",
    # Groceries
    "grocery": "groceries",
    "supermarket": "groceries",
    "food": "groceries",
    "market": "groceries",
    "groceries & food": "groceries",
    # Dining
    "restaurant": "dining",
    "restaurants": "dining",
    "cafe": "dining",
    "coffee": "dining",
    "takeout": "dining",
    "take-out": "dining",
    "takeaway": "dining",
    "food delivery": "dining",
    "eating out": "dining",
    "dining out": "dining",
    "fast food": "dining",
    "bar": "dining",
    # Housing
    "rent": "housing",
    "mortgage": "housing",
    "apartment": "housing",
    "accommodation": "housing",
    "lease": "housing",
    "hoa": "housing",
    # Health
    "pharmacy": "health",
    "medical": "health",
    "clinic": "health",
    "healthcare": "health",
    "health care": "health",
    "doctor": "health",
    "dental": "health",
    "medicine": "health",
    "hospital": "health",
    "fitness": "health",
    "gym": "health",
    "wellness": "health",
    # Transport
    "uber": "transport",
    "taxi": "transport",
    "transit": "transport",
    "parking": "transport",
    "transportation": "transport",
    "public transit": "transport",
    "public transport": "transport",
    "commute": "transport",
    "rideshare": "transport",
    "toll": "transport",
    "tolls": "transport",
    # Utilities
    "internet": "utilities",
    "electricity": "utilities",
    "electric": "utilities",
    "water": "utilities",
    "phone": "utilities",
    "mobile": "utilities",
    "telecom": "utilities",
    "broadband": "utilities",
    "utility": "utilities",
    "bills": "utilities",
    # Software
    "saas": "software",
    "subscription": "software",
    "subscriptions": "software",
    "app": "software",
    "apps": "software",
    "license": "software",
    "licenses": "software",
    # Hosting
    "cloud": "hosting",
    "server": "hosting",
    "servers": "hosting",
    "domain": "hosting",
    "domains": "hosting",
    "web hosting": "hosting",
    "vps": "hosting",
    "infrastructure": "hosting",
    # Shopping
    "retail": "shopping",
    "clothing": "shopping",
    "clothes": "shopping",
    "apparel": "shopping",
    "online shopping": "shopping",
    "furniture": "shopping",
    # Entertainment
    "movies": "entertainment",
    "cinema": "entertainment",
    "music": "entertainment",
    "streaming": "entertainment",
    "gaming": "entertainment",
    "games": "entertainment",
    "concerts": "entertainment",
    "leisure": "entertainment",
    # Travel
    "flight": "travel",
    "flights": "travel",
    "hotel": "travel",
    "hotels": "travel",
    "lodging": "travel",
    "airfare": "travel",
    # Education
    "tuition": "education",
    "course": "education",
    "courses": "education",
    "books": "education",
    "training": "education",
    "school": "education",
    "university": "education",
    # Supplies
    "office supplies": "supplies",
    "stationery": "supplies",
    "paper": "supplies",
    # Services
    "consulting": "services",
    "service": "services",
    "professional services": "services",
    "legal": "services",
    "accounting": "services",
    # Hardware
    "electronics": "hardware",
    "equipment": "hardware",
    "computer": "hardware",
    "laptop": "hardware",
    # Design
    "branding": "design",
    "graphics": "design",
    "creative": "design",
    # Operations
    "ops": "operations",
    "maintenance": "operations",
    "repairs": "operations",
    "admin": "operations",
    # Income synonyms
    "payroll": "salary",
    "wages": "salary",
    "paycheck": "salary",
    "sales": "revenue",
    "retainer": "revenue",
    "freelancing": "freelance",
    "gig": "freelance",
    "reimbursement": "refund",
    "cashback": "refund",
    "rebate": "refund",
}

_INCOME_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "refund",
        re.compile(
            r"\b(refund|cashback|rebate|reimburse(?:ment)?|chargeback|credit\s+memo)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "dividends",
        re.compile(
            r"\b(dividends?|interest\s+income|bank\s+interest|yield\s+payout)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "salary",
        re.compile(
            r"\b(salary|payroll|paycheck|wage|wages|monthly\s+pay|direct\s+deposit)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "freelance",
        re.compile(
            r"\b(freelance|freelancing|upwork|fiverr|toptal|gig)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "revenue",
        re.compile(
            r"\b(workshop|retainer|client|invoice|facilitation|consulting|project\s+fee"
            r"|service\s+fee|studio\s+payment|milestone|sales)\b",
            re.IGNORECASE,
        ),
    ),
)

# Order matters: check specific phrases (e.g. "gas bill", "uber eats", "printer paper")
# before broader terms (e.g. "gas", "uber", "hardware").
_KEYWORD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "utilities",
        re.compile(
            r"\b(electric(?:ity)?|water\s+bill|gas\s+bill|heating\s+bill|internet|telecom"
            r"|mobile\s+plan|phone\s+bill|broadband|fiber|utilit(?:y|ies)|power\s+bill"
            r"|magti|silknet|cellfie|vodafone|verizon|comcast|at&t|t-mobile|telekom)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "fuel",
        re.compile(
            r"\b(shell|bp|exxon(?:mobil)?|chevron|gulf|wissol(?:i)?|rompetrol|lukoil|socar|esso|texaco"
            r"|totalenergies|petrol(?:eum)?|gasoline|diesel|benzin|fuel|fuel\s+station|petrol\s+station"
            r"|gas\s+station|filling\s+station|service\s+station|ev\s+charg(?:ing|er)|supercharger)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "dining",
        re.compile(
            r"\b(starbucks|dunkin|mcdonald'?s?|kfc|burger\s+king|wendy'?s?|chipotle|domino'?s?"
            r"|pizza\s+hut|uber\s*eats|wolt|glovo|doordash|deliveroo|grubhub|caf[eé]|coffee"
            r"|espresso|restaurant|bistro|trattoria|brasserie|burger|pizz(?:a|eria)|sushi|ramen"
            r"|diner|pub|tavern|bar|grill|steakhouse|kebab|shawarma|takeout|takeaway)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "groceries",
        re.compile(
            r"\b(carrefour|agrohub|spar|nikora|goodwill|magniti|ori\s+nabiji|fresco|aldi|lidl"
            r"|walmart|trader\s+joe'?s?|whole\s+foods|kroger|costco|tesco|sainsbury'?s?|rewe"
            r"|edeka|kaufland|migros|supermarket|grocer(?:y|ies)|bakery|butcher|greengrocer"
            r"|hypermarket|minimarket|market)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "transport",
        re.compile(
            r"\b(uber|bolt|lyft|yandex\s+go|freenow|cabify|taxi|cab|metro|bus|tram|train|rail"
            r"|railway|amtrak|eurostar|deutsche\s+bahn|parking|toll|tolls|transit|commute"
            r"|scooter|lime|car\s*wash)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "housing",
        re.compile(
            r"\b(rent|landlord|apartment|mortgage|hoa|condo|lease|property\s+tax"
            r"|home\s+insurance)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "health",
        re.compile(
            r"\b(pharmacy|apothecary|aversi|psp|gpc|cvs|walgreens|hospital|doctor|dental"
            r"|dentist|clinic|medical|medicine|prescription|optician|therap(?:y|ist)|gym"
            r"|fitness|pilates|yoga|health\s+insurance)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "hosting",
        re.compile(
            r"\b(aws|amazon\s+web\s+services|hetzner|cloudflare|vercel|digitalocean|netlify"
            r"|heroku|linode|fly\.io|domain|hosting|server|vps|dns|ssl)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "software",
        re.compile(
            r"\b(figma|github|linear|notion|openai|anthropic|claude|chatgpt|adobe|slack"
            r"|jetbrains|zoom|dropbox|1password|atlassian|jira|microsoft\s+365"
            r"|google\s+workspace|software|saas|licen[cs]e|subscription)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "travel",
        re.compile(
            r"\b(flight|airline|airlines|airways|lufthansa|wizz\s*air|ryanair|delta"
            r"|british\s+airways|turkish\s+airlines|georgian\s+airways|hotel|motel|hostel"
            r"|airbnb|booking\.com|expedia|lodging|resort|baggage)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "education",
        re.compile(
            r"\b(tuition|course|courses|university|college|school|book|books|bookstore"
            r"|udemy|coursera|edx|skillshare|masterclass|textbook|seminar|certification)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "entertainment",
        re.compile(
            r"\b(netflix|spotify|apple\s+music|youtube\s+premium|disney\+|disney\s+plus|hbo"
            r"|hulu|prime\s+video|twitch|cinema|movie|movies|theat(?:er|re)|concert|ticketmaster"
            r"|gaming|steam|playstation|xbox|nintendo|bowling|museum)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "supplies",
        re.compile(
            r"\b(paper|ink|toner|printer|stationery|office\s+supplies|notebooks?|envelopes?"
            r"|folders?|packaging)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "shopping",
        re.compile(
            r"\b(amazon|zara|h&m|uniqlo|nike|adidas|ikea|target|best\s+buy|ebay|etsy"
            r"|aliexpress|temu|shein|electronics|clothing|apparel|shoes|sneakers|retail"
            r"|furniture|department\s+store)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "hardware",
        re.compile(
            r"\b(macbook|laptop|desktop|monitor|keyboard|mouse|webcam|headset|headphones"
            r"|ssd|gpu|cpu|router|iphone|ipad|hardware)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "design",
        re.compile(
            r"\b(dribbble|behance|canva|typeface|font|illustration|branding|ui/ux"
            r"|graphic\s+design|logo\s+design)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "services",
        re.compile(
            r"\b(legal|lawyer|attorney|notary|accountant|accounting|bookkeeping|audit"
            r"|consulting|consultant|contractor|agency|cleaning\s+service|plumbing|electrician"
            r"|courier|fedex|dhl|ups|usps|postage)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "operations",
        re.compile(
            r"\b(coworking|wework|insurance|bank\s+fee|wire\s+fee|maintenance|repairs?"
            r"|storage\s+unit)\b",
            re.IGNORECASE,
        ),
    ),
)


def infer_category(
    counterparty: str | None,
    description: str | None,
    direction: str | None = None,
    existing: str | None = None,
) -> str | None:
    """Return a canonical lowercase category, preserving non-generic custom categories."""
    raw = existing.strip().lower() if isinstance(existing, str) else ""

    if raw and raw not in _GENERIC_CATEGORIES:
        if raw in _CANONICAL_SET:
            return raw
        if raw in _CATEGORY_SYNONYMS:
            return _CATEGORY_SYNONYMS[raw]
        return raw

    haystack = " ".join(part.strip() for part in (counterparty or "", description or "") if part)
    normalized_dir = direction.strip().lower() if isinstance(direction, str) else ""

    if haystack:
        if normalized_dir == "income":
            for category, pattern in _INCOME_PATTERNS:
                if pattern.search(haystack):
                    return category
        else:
            for category, pattern in _KEYWORD_PATTERNS:
                if pattern.search(haystack):
                    return category
            if normalized_dir != "expense":
                for category, pattern in _INCOME_PATTERNS:
                    if pattern.search(haystack):
                        return category

    if raw and raw not in _EMPTY_SENTINELS:
        return raw
    return None

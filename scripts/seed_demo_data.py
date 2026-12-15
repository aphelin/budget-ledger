#!/usr/bin/env python3
"""Idempotent demo seeder for the Budget Ledger Docker stack.

Populates PostgreSQL (`documents`, `entries`, `chunks`, `category_budgets`),
LangGraph approval checkpoints (for pending documents), and Floci S3
(`originals/<sha256>`) with 100 realistic, multi-format synthetic financial
documents spanning January 2026 through December 2026 using local Ollama
`embeddinggemma` embeddings and ZERO Cerebras / hosted LLM tokens.

Usage (inside the running `api` container where env vars are already set):
    docker compose exec -T api /app/.venv/bin/python - < scripts/seed_demo_data.py
    docker compose exec -T api /app/.venv/bin/python - --reset-budgets < scripts/seed_demo_data.py

Usage (from host if DATABASE_URL, S3_ENDPOINT_URL, OLLAMA_URL are reachable):
    uv run --project backend python scripts/seed_demo_data.py
"""

from __future__ import annotations

import argparse
import hashlib
import io
import math
import os
import sys
import time
import zipfile
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid5

# Ensure `ledger` package is importable both in-container (/app) and from host (backend/).
for _candidate in (Path("/app"), Path(__file__).resolve().parent.parent / "backend"):
    if _candidate.is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

import boto3
import httpx
from botocore.config import Config
from botocore.exceptions import ClientError
from docx import Document as WordDocument
from langgraph.checkpoint.postgres import PostgresSaver
from PIL import Image, ImageDraw, ImageFont
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from ledger import db
from ledger.approval import ApprovalFlow
from ledger.auth import DEMO_USER_ID
from ledger.documents import MEDIA_TYPES, contains_excerpt
from ledger.providers import VECTOR_DIMENSIONS
from ledger.schemas import CategoryBudget, DraftValues, SourcePage
from ledger.search import INSERT_CHUNK, chunks_from_pages, vector_literal
from ledger.subscriptions import DEMO_SUBSCRIPTION_SEEDS, seed_demo_subscriptions

try:
    from reportlab.lib import colors as rl_colors
    from reportlab.lib.pagesizes import A4 as RL_A4
    from reportlab.pdfgen import canvas as rl_canvas

    HAS_REPORTLAB = True
except ImportError:
    HAS_REPORTLAB = False


SEED_NAMESPACE = UUID("6b8a2f14-9c3d-4e5a-8b71-2026b0d9e701")
FIXED_DOCX_DT = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
FIXED_ZIP_TIME = (2026, 1, 1, 12, 0, 0)
DEFAULT_CURRENCY = "USD"

DEFAULT_BUDGETS: list[tuple[str, str]] = [
    ("groceries", "500.00"),
    ("fuel", "200.00"),
    ("dining", "180.00"),
    ("transport", "100.00"),
    ("utilities", "165.00"),
    ("software", "200.00"),
    ("shopping", "220.00"),
    ("health", "110.00"),
]

# Multi-currency assignment across the 100 synthetic demo references:
# 55 USD (default), 22 EUR, 10 GBP, 6 GEL, 4 CHF, 3 CAD.
REFERENCE_CURRENCIES: dict[str, str] = {
    # GEL (6)
    "AGH-2603-512": "GEL",
    "AGH-2612-102": "GEL",
    "WSL-2604-315": "GEL",
    "WSL-2611-112": "GEL",
    "WLT-2605-933": "GEL",
    "WLT-2610-415": "GEL",
    # CHF (4)
    "INV-HD-2026-07": "CHF",
    "FRL-2026-092": "CHF",
    "BKG-2026-7412": "CHF",
    "DNT-2026-08": "CHF",
    # CAD (3)
    "UNQ-2609-440": "CAD",
    "FRL-2026-021": "CAD",
    "INV-KL-2026-12": "CAD",
    # GBP (10)
    "BP-2602-118": "GBP",
    "BP-2610-559": "GBP",
    "SHL-2601-219": "GBP",
    "SHL-2607-650": "GBP",
    "SHL-2612-204": "GBP",
    "ORL-2026-02": "GBP",
    "APX-2026-Q2": "GBP",
    "APX-2026-Q4": "GBP",
    "FIT-2026-05": "GBP",
    "FIT-2026-12": "GBP",
    # EUR (22)
    "CRF-2601-104": "EUR",
    "LDL-2602-308": "EUR",
    "LDL-2612-408": "EUR",
    "SPR-2604-609": "EUR",
    "LH-2026-0392": "EUR",
    "LH-2026-1084": "EUR",
    "HTZ-2026-01": "EUR",
    "HTZ-2026-12": "EUR",
    "AMZ-2606-7731": "EUR",
    "BVD-2603-771": "EUR",
    "BVD-2608-610": "EUR",
    "BVD-2612-901": "EUR",
    "BLT-2602-882": "EUR",
    "BLT-2612-119": "EUR",
    "WLT-2612-305": "EUR",
    "INV-NC-2026-04": "EUR",
    "IKA-2604-842": "EUR",
    "IKA-2612-519": "EUR",
    "RMP-2605-402": "EUR",
    "FBN-2026-03": "EUR",
    "FBN-2026-10": "EUR",
    "MTP-2026-05": "EUR",
}

FileFormat = Literal["pdf", "png", "jpg", "docx", "txt"]


@dataclass(frozen=True)
class SeedSpec:
    slug: str
    fmt: FileFormat
    doc_status: Literal["approved", "pending"]
    direction: Literal["income", "expense"]
    entry_status: Literal["paid", "open"]
    counterparty: str
    reference: str
    description: str
    category: str
    amount: Decimal
    issued_on: date
    paid_on: date | None
    line_items: tuple[tuple[str, int, Decimal], ...]
    currency: str = DEFAULT_CURRENCY
    due_on: date | None = None
    notes: str = ""

    @property
    def filename(self) -> str:
        return f"{self.issued_on.isoformat()}-{self.slug}.{self.fmt}"

    @property
    def media_type(self) -> str:
        return MEDIA_TYPES[f".{self.fmt}"]

    @property
    def evidence(self) -> str:
        return f"Total: {self.currency} {self.amount:.2f}"


def _d(val: str) -> Decimal:
    return Decimal(val).quantize(Decimal("0.01"))


def _dt(y: int, m: int, day: int) -> date:
    return date(y, m, day)


def _split_items(
    total: Decimal, labels: tuple[str, ...]
) -> tuple[tuple[str, int, Decimal], ...]:
    """Deterministically split a total across 1-3 line items that sum exactly to total."""
    if len(labels) == 1:
        return ((labels[0], 1, total),)
    weights = [55, 30, 15][: len(labels)]
    weight_sum = sum(weights)
    parts: list[Decimal] = []
    running = Decimal("0.00")
    for idx, weight in enumerate(weights):
        if idx == len(weights) - 1:
            part = (total - running).quantize(Decimal("0.01"))
        else:
            part = (total * Decimal(weight) / Decimal(weight_sum)).quantize(Decimal("0.01"))
            running += part
        parts.append(part)
    return tuple((label, 1, amt) for label, amt in zip(labels, parts, strict=True))


def _spec(
    idx: int,
    fmt: FileFormat,
    doc_status: Literal["approved", "pending"],
    direction: Literal["income", "expense"],
    entry_status: Literal["paid", "open"],
    counterparty: str,
    ref: str,
    description: str,
    category: str,
    amount: str,
    issued: tuple[int, int, int],
    paid: tuple[int, int, int] | None,
    items: tuple[str, ...],
    due: tuple[int, int, int] | None = None,
    notes: str = "",
) -> SeedSpec:
    amt = _d(amount)
    issued_on = _dt(*issued)
    paid_on = _dt(*paid) if paid is not None else None
    due_on = _dt(*due) if due is not None else None
    slug_base = "".join(ch if ch.isalnum() else "-" for ch in counterparty.lower())
    while "--" in slug_base:
        slug_base = slug_base.replace("--", "-")
    slug = f"{slug_base.strip('-')[:24]}-{idx:03d}"
    return SeedSpec(
        slug=slug,
        fmt=fmt,
        doc_status=doc_status,
        direction=direction,
        entry_status=entry_status,
        counterparty=counterparty,
        reference=ref,
        description=description,
        category=category,
        amount=amt,
        issued_on=issued_on,
        paid_on=paid_on,
        line_items=_split_items(amt, items),
        currency=REFERENCE_CURRENCIES.get(ref, DEFAULT_CURRENCY),
        due_on=due_on,
        notes=notes,
    )


def build_seed_specs() -> list[SeedSpec]:
    """Return 100 diverse, realistic financial documents spanning Jan–Dec 2026.

    Distribution:
      - Months: Jan–Apr (8 each), May (9), Jun–Nov (8 each), Dec (11) = 100 total
      - Status: 90 approved+paid, 7 approved+open, 3 pending = 100 total
      - Format: 30 pdf, 22 png, 18 jpg, 15 docx, 15 txt = 100 total
    """
    specs: list[SeedSpec] = [
        # ============================ JANUARY 2026 (8) ============================
        _spec(
            1, "pdf", "approved", "income", "paid", "Meridian Labs", "PAY-2026-01",
            "January 2026 monthly engineering salary", "salary", "3850.00",
            (2026, 1, 2), (2026, 1, 2),
            ("Base Monthly Salary - Jan 2026", "Remote Equipment Allowance"),
            notes="Direct payroll credit to primary USD account.",
        ),
        _spec(
            2, "pdf", "approved", "expense", "paid", "Riverside Apartments", "RENT-2026-01",
            "January apartment lease and building maintenance", "housing", "1150.00",
            (2026, 1, 3), (2026, 1, 3),
            ("Monthly Apartment Rent - Unit 4B", "Building Common Area Fee"),
            notes="Standing transfer settled via SEPA.",
        ),
        _spec(
            3, "png", "approved", "expense", "paid", "Carrefour", "CRF-2601-104",
            "Weekly household groceries and fresh produce", "groceries", "94.60",
            (2026, 1, 8), (2026, 1, 8),
            ("Fresh Produce & Dairy", "Pantry Staples & Bakery", "Household Essentials"),
        ),
        _spec(
            4, "jpg", "approved", "expense", "paid", "Shell", "SHL-2601-219",
            "Unleaded petrol tank refill at highway station", "fuel", "64.40",
            (2026, 1, 12), (2026, 1, 12),
            ("Shell V-Power Unleaded 95 (38.2L)",),
        ),
        _spec(
            5, "txt", "approved", "expense", "paid", "City Power", "CPW-2026-01",
            "January residential electricity supply statement", "utilities", "78.30",
            (2026, 1, 16), (2026, 1, 18),
            ("Electricity Consumption (312 kWh)", "Grid Distribution Charge"),
        ),
        _spec(
            6, "pdf", "approved", "expense", "paid", "Figma", "FIG-2026-01",
            "Figma Professional monthly design seat", "software", "15.00",
            (2026, 1, 19), (2026, 1, 19),
            ("Figma Professional Seat - Monthly",),
        ),
        _spec(
            7, "png", "approved", "expense", "paid", "Starbucks", "SBX-2601-411",
            "Morning espresso and almond croissant before client sync", "dining", "14.80",
            (2026, 1, 22), (2026, 1, 22),
            ("Flat White Grande", "Almond Croissant"),
        ),
        _spec(
            8, "docx", "approved", "expense", "paid", "Hetzner", "HTZ-2026-01",
            "Dedicated cloud VPS and automated backups", "hosting", "34.90",
            (2026, 1, 27), (2026, 1, 28),
            ("CX42 Cloud Server - Falkenstein", "Automated Snapshot Storage"),
        ),

        # ============================ FEBRUARY 2026 (8) ===========================
        _spec(
            9, "pdf", "approved", "income", "paid", "Meridian Labs", "PAY-2026-02",
            "February 2026 monthly engineering salary", "salary", "3850.00",
            (2026, 2, 2), (2026, 2, 2),
            ("Base Monthly Salary - Feb 2026", "Remote Equipment Allowance"),
        ),
        _spec(
            10, "pdf", "approved", "expense", "paid", "Riverside Apartments", "RENT-2026-02",
            "February apartment lease and building maintenance", "housing", "1150.00",
            (2026, 2, 3), (2026, 2, 3),
            ("Monthly Apartment Rent - Unit 4B", "Building Common Area Fee"),
        ),
        _spec(
            11, "png", "approved", "expense", "paid", "Lidl", "LDL-2602-308",
            "Mid-month supermarket grocery run", "groceries", "76.25",
            (2026, 2, 7), (2026, 2, 7),
            ("Organic Vegetables & Fruit", "Pasta, Olive Oil & Cheese"),
        ),
        _spec(
            12, "jpg", "approved", "expense", "paid", "BP", "BP-2602-118",
            "Diesel refill and windshield fluid", "fuel", "58.90",
            (2026, 2, 11), (2026, 2, 11),
            ("BP Ultimate Diesel (34.5L)", "Winter Screenwash 4L"),
        ),
        _spec(
            13, "txt", "approved", "expense", "paid", "O'Reilly", "ORL-2026-02",
            "O'Reilly learning platform monthly membership", "education", "49.00",
            (2026, 2, 14), (2026, 2, 14),
            ("O'Reilly Online Learning Subscription",),
        ),
        _spec(
            14, "png", "approved", "expense", "paid", "Bolt", "BLT-2602-882",
            "Airport and downtown rideshare trips", "transport", "24.60",
            (2026, 2, 18), (2026, 2, 18),
            ("City Center to Tech Hub Ride", "Evening Return Ride"),
        ),
        _spec(
            15, "docx", "approved", "income", "paid", "Cobalt Analytics", "FRL-2026-021",
            "Freelance data pipeline architecture review", "freelance", "680.00",
            (2026, 2, 20), (2026, 2, 24),
            ("Architecture Audit Workshop (4h)", "Written Recommendations Report"),
        ),
        _spec(
            16, "txt", "approved", "expense", "paid", "Netflix", "NFX-2026-02",
            "Monthly streaming subscription", "entertainment", "17.99",
            (2026, 2, 26), (2026, 2, 26),
            ("Netflix Standard 4K Monthly Plan",),
        ),

        # ============================ MARCH 2026 (8) ==============================
        _spec(
            17, "pdf", "approved", "income", "paid", "Meridian Labs", "PAY-2026-03",
            "March 2026 monthly engineering salary", "salary", "3850.00",
            (2026, 3, 2), (2026, 3, 2),
            ("Base Monthly Salary - Mar 2026", "Remote Equipment Allowance"),
        ),
        _spec(
            18, "pdf", "approved", "expense", "paid", "Riverside Apartments", "RENT-2026-03",
            "March apartment lease and building maintenance", "housing", "1150.00",
            (2026, 3, 3), (2026, 3, 3),
            ("Monthly Apartment Rent - Unit 4B", "Building Common Area Fee"),
        ),
        _spec(
            19, "pdf", "approved", "expense", "paid", "Lufthansa", "LH-2026-0392",
            "Round-trip economy flight to Munich conference", "travel", "286.40",
            (2026, 3, 6), (2026, 3, 6),
            ("Outbound Flight LH1422", "Return Flight LH1427", "Seat Selection & Taxes"),
        ),
        _spec(
            20, "png", "approved", "expense", "paid", "Agrohub", "AGH-2603-512",
            "Fresh market produce, cheeses, and meats", "groceries", "108.40",
            (2026, 3, 10), (2026, 3, 10),
            ("Artisan Bakery & Dairy", "Farm Produce & Poultry", "Coffee Beans"),
        ),
        _spec(
            21, "jpg", "approved", "expense", "paid", "Bistro Verde", "BVD-2603-771",
            "Team dinner with visiting partners", "dining", "68.50",
            (2026, 3, 14), (2026, 3, 14),
            ("Seasonal Mains (x2)", "Appetizers & Sparkling Water"),
        ),
        _spec(
            22, "txt", "approved", "expense", "paid", "FiberNet Telecom", "FBN-2026-03",
            "Gigabit home fiber internet service", "utilities", "44.90",
            (2026, 3, 18), (2026, 3, 19),
            ("1 Gbps Symmetrical Fiber Plan - March",),
        ),
        _spec(
            23, "docx", "approved", "expense", "paid", "Linear", "LIN-2026-03",
            "Linear Plus workspace seat subscription", "software", "24.00",
            (2026, 3, 21), (2026, 3, 21),
            ("Linear Plus Seats (2 users)",),
        ),
        _spec(
            24, "jpg", "approved", "expense", "paid", "City Pharmacy", "CPH-2603-190",
            "Prescription allergy medication and vitamins", "health", "36.80",
            (2026, 3, 26), (2026, 3, 26),
            ("Antihistamine 30-Pack", "Vitamin D3 & Electrolytes"),
        ),

        # ============================ APRIL 2026 (8) ==============================
        _spec(
            25, "pdf", "approved", "income", "paid", "Meridian Labs", "PAY-2026-04",
            "April 2026 monthly engineering salary", "salary", "3850.00",
            (2026, 4, 2), (2026, 4, 2),
            ("Base Monthly Salary - Apr 2026", "Remote Equipment Allowance"),
        ),
        _spec(
            26, "pdf", "approved", "expense", "paid", "Riverside Apartments", "RENT-2026-04",
            "April apartment lease and building maintenance", "housing", "1150.00",
            (2026, 4, 3), (2026, 4, 3),
            ("Monthly Apartment Rent - Unit 4B", "Building Common Area Fee"),
        ),
        _spec(
            27, "docx", "approved", "income", "paid", "Nordik Commerce", "INV-NC-2026-04",
            "Q2 storefront optimization retainer milestone", "revenue", "1450.00",
            (2026, 4, 7), (2026, 4, 10),
            ("Checkout Funnel Audit", "Frontend Performance Implementation"),
        ),
        _spec(
            28, "png", "approved", "expense", "paid", "Spar", "SPR-2604-609",
            "Groceries and weekend breakfast supplies", "groceries", "63.80",
            (2026, 4, 11), (2026, 4, 11),
            ("Fresh Fruit & Yogurt", "Bread, Eggs & Cold Cuts"),
        ),
        _spec(
            29, "jpg", "approved", "expense", "paid", "Wissol", "WSL-2604-315",
            "Petrol refill before weekend road trip", "fuel", "61.20",
            (2026, 4, 15), (2026, 4, 15),
            ("Eco Premium Petrol 95 (36.0L)",),
        ),
        _spec(
            30, "jpg", "approved", "expense", "paid", "IKEA", "IKA-2604-842",
            "Home office desk lamp and cable organizers", "shopping", "114.50",
            (2026, 4, 19), (2026, 4, 19),
            ("LED Architect Desk Lamp", "Under-Desk Cable Tray Set", "Storage Boxes"),
        ),
        _spec(
            31, "pdf", "approved", "expense", "paid", "Birch Paper", "BRP-2026-04",
            "Recycled printer paper, notebooks, and folders", "supplies", "42.30",
            (2026, 4, 23), (2026, 4, 24),
            ("A4 Recycled Paper 5-Ream Box", "Dot-Grid Notebooks (x3)"),
        ),
        _spec(
            32, "txt", "approved", "expense", "paid", "GitHub", "GHB-2026-04",
            "GitHub Pro and Copilot individual plan", "software", "19.00",
            (2026, 4, 28), (2026, 4, 28),
            ("GitHub Copilot Individual", "GitHub Pro Add-on"),
        ),

        # ============================ MAY 2026 (9) ================================
        _spec(
            33, "pdf", "approved", "income", "paid", "Meridian Labs", "PAY-2026-05",
            "May 2026 monthly engineering salary", "salary", "3850.00",
            (2026, 5, 2), (2026, 5, 2),
            ("Base Monthly Salary - May 2026", "Remote Equipment Allowance"),
        ),
        _spec(
            34, "pdf", "approved", "expense", "paid", "Riverside Apartments", "RENT-2026-05",
            "May apartment lease and building maintenance", "housing", "1150.00",
            (2026, 5, 3), (2026, 5, 3),
            ("Monthly Apartment Rent - Unit 4B", "Building Common Area Fee"),
        ),
        _spec(
            35, "png", "approved", "expense", "paid", "Trader Joe's", "TJ-2605-210",
            "Specialty pantry items and weekly produce", "groceries", "87.90",
            (2026, 5, 6), (2026, 5, 6),
            ("Organic Greens & Berries", "Frozen Entrees & Nuts", "Cold Brew Concentrate"),
        ),
        _spec(
            36, "png", "approved", "expense", "paid", "Wolt", "WLT-2605-933",
            "Thai curry dinner delivery during sprint release", "dining", "32.40",
            (2026, 5, 11), (2026, 5, 11),
            ("Green Curry & Jasmine Rice", "Spring Rolls & Delivery Fee"),
        ),
        _spec(
            37, "jpg", "approved", "expense", "paid", "Rompetrol", "RMP-2605-402",
            "Highway fuel stop and car wash", "fuel", "67.50",
            (2026, 5, 15), (2026, 5, 15),
            ("Efix S Petrol 98 (35.1L)", "Express Wash"),
        ),
        _spec(
            38, "txt", "approved", "expense", "paid", "Water Works", "WWK-2026-05",
            "Bi-monthly municipal water and sewage bill", "utilities", "36.40",
            (2026, 5, 18), (2026, 5, 20),
            ("Cold Water Supply (18 m3)", "Municipal Waste Water Fee"),
        ),
        _spec(
            39, "pdf", "approved", "expense", "paid", "FitClub Gym", "FIT-2026-05",
            "Monthly athletic club membership", "health", "55.00",
            (2026, 5, 21), (2026, 5, 21),
            ("All-Access Gym & Pool Membership",),
        ),
        _spec(
            40, "png", "approved", "expense", "paid", "Metro Pass", "MTP-2026-05",
            "Monthly city metro and tram transit pass", "transport", "38.00",
            (2026, 5, 24), (2026, 5, 24),
            ("30-Day Unlimited Zone A-B Transit Card",),
        ),
        _spec(
            41, "txt", "approved", "expense", "paid", "Spotify", "SPT-2026-05",
            "Spotify Duo monthly music plan", "entertainment", "14.99",
            (2026, 5, 28), (2026, 5, 28),
            ("Spotify Duo Subscription - May 2026",),
        ),

        # ============================ JUNE 2026 (8) ===============================
        _spec(
            42, "pdf", "approved", "income", "paid", "Meridian Labs", "PAY-2026-06",
            "June 2026 monthly engineering salary", "salary", "3850.00",
            (2026, 6, 2), (2026, 6, 2),
            ("Base Monthly Salary - Jun 2026", "Remote Equipment Allowance"),
        ),
        _spec(
            43, "pdf", "approved", "expense", "paid", "Riverside Apartments", "RENT-2026-06",
            "June apartment lease and building maintenance", "housing", "1150.00",
            (2026, 6, 3), (2026, 6, 3),
            ("Monthly Apartment Rent - Unit 4B", "Building Common Area Fee"),
        ),
        _spec(
            44, "docx", "approved", "expense", "paid", "Apex Accounting", "APX-2026-Q2",
            "Quarterly bookkeeping and VAT return filing", "services", "195.00",
            (2026, 6, 9), (2026, 6, 12),
            ("Q2 Ledger Reconciliation", "Quarterly Tax Filing Submission"),
        ),
        _spec(
            45, "png", "approved", "expense", "paid", "Carrefour", "CRF-2606-217",
            "Summer produce and household grocery shop", "groceries", "112.10",
            (2026, 6, 13), (2026, 6, 13),
            ("Fresh Seafood & Produce", "Beverages & Dairy", "Cleaning Supplies"),
        ),
        _spec(
            46, "txt", "approved", "expense", "paid", "Cloudflare", "CFL-2026-06",
            "Cloudflare Pro zone and DNS routing", "hosting", "25.00",
            (2026, 6, 17), (2026, 6, 17),
            ("Cloudflare Pro Plan - Primary Domain",),
        ),
        _spec(
            47, "png", "approved", "expense", "paid", "Blue Bottle", "BBL-2606-504",
            "Iced lattes and whole bean coffee bag", "dining", "26.50",
            (2026, 6, 20), (2026, 6, 20),
            ("New Orleans Iced Coffee (x2)", "Single Origin Whole Beans 300g"),
        ),
        _spec(
            48, "jpg", "approved", "expense", "paid", "Amazon EU", "AMZ-2606-7731",
            "USB-C hub, braided cables, and laptop stand", "shopping", "89.90",
            (2026, 6, 24), (2026, 6, 24),
            ("7-in-1 Aluminum USB-C Hub", "Adjustable Laptop Stand"),
        ),
        _spec(
            49, "pdf", "approved", "expense", "paid", "Notion", "NTN-2026-06",
            "Notion Plus workspace billing", "software", "18.00",
            (2026, 6, 27), (2026, 6, 27),
            ("Notion Plus Monthly Workspace",),
        ),

        # ============================ JULY 2026 (8) ===============================
        _spec(
            50, "pdf", "approved", "income", "paid", "Meridian Labs", "PAY-2026-07",
            "July 2026 monthly engineering salary", "salary", "3850.00",
            (2026, 7, 2), (2026, 7, 2),
            ("Base Monthly Salary - Jul 2026", "Remote Equipment Allowance"),
        ),
        _spec(
            51, "pdf", "approved", "expense", "paid", "Riverside Apartments", "RENT-2026-07",
            "July apartment lease and building maintenance", "housing", "1150.00",
            (2026, 7, 3), (2026, 7, 3),
            ("Monthly Apartment Rent - Unit 4B", "Building Common Area Fee"),
        ),
        _spec(
            52, "pdf", "approved", "expense", "paid", "Booking.com", "BKG-2026-7412",
            "Three-night boutique hotel stay in Vienna", "travel", "342.00",
            (2026, 7, 8), (2026, 7, 8),
            ("Hotel Altstadt Deluxe Room (3 nights)", "City Occupancy Tax"),
        ),
        _spec(
            53, "docx", "approved", "income", "paid", "Helvetia Digital", "INV-HD-2026-07",
            "Client design system component library delivery", "revenue", "1680.00",
            (2026, 7, 12), (2026, 7, 15),
            ("Token & Accessibility Specification", "React Component Kit Handover"),
        ),
        _spec(
            54, "png", "approved", "expense", "paid", "Lidl", "LDL-2607-419",
            "Weekly fruit, salad greens, and pantry items", "groceries", "81.35",
            (2026, 7, 17), (2026, 7, 17),
            ("Summer Fruit & Salads", "Grill Meats & Marinades"),
        ),
        _spec(
            55, "jpg", "approved", "expense", "paid", "Shell", "SHL-2607-650",
            "Full fuel tank for coastal summer trip", "fuel", "71.80",
            (2026, 7, 21), (2026, 7, 21),
            ("Shell FuelSave 95 (42.0L)",),
        ),
        _spec(
            56, "png", "approved", "expense", "paid", "Uber", "UBR-2607-334",
            "Train station transfer and evening city ride", "transport", "29.40",
            (2026, 7, 25), (2026, 7, 25),
            ("Airport Express Transfer", "Evening Downtown Trip"),
        ),
        _spec(
            57, "jpg", "approved", "expense", "paid", "Cinema House", "CNH-2607-118",
            "Two IMAX movie tickets and concessions", "entertainment", "34.00",
            (2026, 7, 29), (2026, 7, 29),
            ("Evening IMAX Tickets (x2)", "Popcorn & Drinks Combo"),
        ),

        # ============================ AUGUST 2026 (8) =============================
        _spec(
            58, "pdf", "approved", "income", "paid", "Meridian Labs", "PAY-2026-08",
            "August 2026 monthly engineering salary", "salary", "3850.00",
            (2026, 8, 3), (2026, 8, 3),
            ("Base Monthly Salary - Aug 2026", "Remote Equipment Allowance"),
        ),
        _spec(
            59, "pdf", "approved", "expense", "paid", "Riverside Apartments", "RENT-2026-08",
            "August apartment lease and building maintenance", "housing", "1150.00",
            (2026, 8, 4), (2026, 8, 4),
            ("Monthly Apartment Rent - Unit 4B", "Building Common Area Fee"),
        ),
        _spec(
            60, "png", "approved", "expense", "paid", "Agrohub", "AGH-2608-291",
            "Organic groceries and fresh deli selection", "groceries", "96.50",
            (2026, 8, 8), (2026, 8, 8),
            ("Fresh Market Produce", "Artisan Cheese & Olive Oil", "Sourdough & Pastries"),
        ),
        _spec(
            61, "txt", "approved", "expense", "paid", "City Power", "CPW-2026-08",
            "August residential electricity with AC usage", "utilities", "92.60",
            (2026, 8, 13), (2026, 8, 15),
            ("Electricity Consumption (378 kWh)", "Grid Distribution Charge"),
        ),
        _spec(
            62, "jpg", "approved", "expense", "paid", "Dental Studio", "DNT-2026-08",
            "Annual dental hygiene cleaning and checkup", "health", "95.00",
            (2026, 8, 17), (2026, 8, 17),
            ("Routine Dental Examination", "Ultrasonic Cleaning & Polish"),
        ),
        _spec(
            63, "pdf", "approved", "expense", "paid", "OpenAI", "OAI-2026-08",
            "OpenAI API developer usage and Plus seat", "software", "42.50",
            (2026, 8, 21), (2026, 8, 21),
            ("ChatGPT Plus Monthly Seat", "API Token Usage - August"),
        ),
        _spec(
            64, "docx", "approved", "expense", "paid", "Birch Paper", "BRP-2026-08",
            "Shipping envelopes, labels, and ink cartridges", "supplies", "38.70",
            (2026, 8, 24), (2026, 8, 25),
            ("Thermal Shipping Labels (500ct)", "Archival Folders & Ink"),
        ),
        _spec(
            65, "png", "approved", "expense", "paid", "Bistro Verde", "BVD-2608-610",
            "Weekend brunch with friends on the terrace", "dining", "49.20",
            (2026, 8, 29), (2026, 8, 29),
            ("Shakshuka & Avocado Toast", "Fresh Juices & Cappuccinos"),
        ),

        # ============================ SEPTEMBER 2026 (8) ==========================
        _spec(
            66, "pdf", "approved", "income", "paid", "Meridian Labs", "PAY-2026-09",
            "September 2026 monthly engineering salary", "salary", "3850.00",
            (2026, 9, 2), (2026, 9, 2),
            ("Base Monthly Salary - Sep 2026", "Remote Equipment Allowance"),
        ),
        _spec(
            67, "pdf", "approved", "expense", "paid", "Riverside Apartments", "RENT-2026-09",
            "September apartment lease and building maintenance", "housing", "1150.00",
            (2026, 9, 3), (2026, 9, 3),
            ("Monthly Apartment Rent - Unit 4B", "Building Common Area Fee"),
        ),
        _spec(
            68, "docx", "approved", "income", "paid", "Solis Studio", "FRL-2026-092",
            "Freelance TypeScript performance tuning sprint", "freelance", "740.00",
            (2026, 9, 8), (2026, 9, 11),
            ("Bundle Analysis & Profiling", "Core Web Vitals Remediation"),
        ),
        _spec(
            69, "png", "approved", "expense", "paid", "Spar", "SPR-2609-712",
            "Weekly household grocery restock", "groceries", "74.15",
            (2026, 9, 12), (2026, 9, 12),
            ("Fresh Produce & Bread", "Dairy & Breakfast Grains"),
        ),
        _spec(
            70, "txt", "approved", "expense", "paid", "Coursera", "CRS-2026-09",
            "Coursera Plus monthly specialization access", "education", "54.00",
            (2026, 9, 15), (2026, 9, 15),
            ("Coursera Plus Monthly Plan - September",),
        ),
        _spec(
            71, "jpg", "approved", "expense", "paid", "Uniqlo", "UNQ-2609-440",
            "Autumn merino sweater and cotton overshirt", "shopping", "109.80",
            (2026, 9, 19), (2026, 9, 19),
            ("Extra Fine Merino Crew Sweater", "Brushed Cotton Overshirt"),
        ),
        _spec(
            72, "pdf", "approved", "expense", "paid", "Vercel", "VCL-2026-09",
            "Vercel Pro hosting and edge bandwidth", "hosting", "22.00",
            (2026, 9, 23), (2026, 9, 23),
            ("Vercel Pro Team Seat", "Additional Edge Requests"),
        ),
        _spec(
            73, "png", "approved", "expense", "paid", "City Parking", "CPK-2609-808",
            "Monthly downtown garage commuter pass", "transport", "45.00",
            (2026, 9, 27), (2026, 9, 27),
            ("Central Garage Weekday Pass - Sep",),
        ),

        # ============================ OCTOBER 2026 (8) ============================
        _spec(
            74, "pdf", "approved", "income", "paid", "Meridian Labs", "PAY-2026-10",
            "October 2026 monthly engineering salary", "salary", "3950.00",
            (2026, 10, 2), (2026, 10, 2),
            ("Base Monthly Salary - Oct 2026", "Q4 Merit Adjustment"),
        ),
        _spec(
            75, "pdf", "approved", "expense", "paid", "Riverside Apartments", "RENT-2026-10",
            "October apartment lease and building maintenance", "housing", "1150.00",
            (2026, 10, 3), (2026, 10, 3),
            ("Monthly Apartment Rent - Unit 4B", "Building Common Area Fee"),
        ),
        _spec(
            76, "pdf", "approved", "expense", "paid", "Lufthansa", "LH-2026-1084",
            "Direct flight to Berlin product summit", "travel", "218.60",
            (2026, 10, 7), (2026, 10, 7),
            ("Round-Trip Economy Ticket BER", "Airport Security & Carrier Fee"),
        ),
        _spec(
            77, "png", "approved", "expense", "paid", "Trader Joe's", "TJ-2610-330",
            "Autumn grocery haul and roasted coffee", "groceries", "92.40",
            (2026, 10, 11), (2026, 10, 11),
            ("Seasonal Squash & Apples", "Artisan Pasta & Sauces", "Dark Roast Coffee"),
        ),
        _spec(
            78, "jpg", "approved", "expense", "paid", "BP", "BP-2610-559",
            "Petrol tank refill after regional drive", "fuel", "63.10",
            (2026, 10, 15), (2026, 10, 15),
            ("BP Super 95 Unleaded (37.8L)",),
        ),
        _spec(
            79, "docx", "approved", "expense", "paid", "Adobe", "ADB-2026-10",
            "Adobe Creative Cloud All Apps monthly license", "software", "62.49",
            (2026, 10, 19), (2026, 10, 19),
            ("Creative Cloud All Apps Plan - Oct",),
        ),
        _spec(
            80, "png", "approved", "expense", "paid", "Wolt", "WLT-2610-415",
            "Ramen and gyoza delivery for late work night", "dining", "29.80",
            (2026, 10, 23), (2026, 10, 23),
            ("Tonkotsu Ramen Bowl", "Pan-Fried Gyoza & Delivery"),
        ),
        _spec(
            81, "txt", "approved", "expense", "paid", "FiberNet Telecom", "FBN-2026-10",
            "October gigabit fiber broadband invoice", "utilities", "44.90",
            (2026, 10, 27), (2026, 10, 28),
            ("1 Gbps Symmetrical Fiber Plan - October",),
        ),

        # ============================ NOVEMBER 2026 (8) ===========================
        _spec(
            82, "pdf", "approved", "income", "paid", "Meridian Labs", "PAY-2026-11",
            "November 2026 monthly engineering salary", "salary", "3950.00",
            (2026, 11, 2), (2026, 11, 2),
            ("Base Monthly Salary - Nov 2026", "Remote Equipment Allowance"),
        ),
        _spec(
            83, "pdf", "approved", "expense", "paid", "Riverside Apartments", "RENT-2026-11",
            "November apartment lease and building maintenance", "housing", "1150.00",
            (2026, 11, 3), (2026, 11, 3),
            ("Monthly Apartment Rent - Unit 4B", "Building Common Area Fee"),
        ),
        _spec(
            84, "png", "approved", "expense", "paid", "Carrefour", "CRF-2611-889",
            "Weekly groceries and winter pantry stocking", "groceries", "118.70",
            (2026, 11, 8), (2026, 11, 8),
            ("Fresh Meat & Vegetables", "Olive Oil, Rice & Spices", "Dairy & Bakery"),
        ),
        _spec(
            85, "jpg", "approved", "expense", "paid", "Wissol", "WSL-2611-112",
            "Petrol refill and winter tire pressure check", "fuel", "59.40",
            (2026, 11, 12), (2026, 11, 12),
            ("Eco Premium Petrol 95 (35.4L)",),
        ),
        _spec(
            86, "txt", "approved", "expense", "paid", "Netflix", "NFX-2026-11",
            "Monthly streaming subscription", "entertainment", "17.99",
            (2026, 11, 16), (2026, 11, 16),
            ("Netflix Standard 4K Monthly Plan",),
        ),
        _spec(
            87, "png", "approved", "expense", "paid", "Starbucks", "SBX-2611-629",
            "Coffee meeting with product advisor", "dining", "19.40",
            (2026, 11, 20), (2026, 11, 20),
            ("Oat Cappuccino (x2)", "Pumpkin Loaf Slices (x2)"),
        ),
        # OPEN #1 (Nov expense — carries into Dec 2026 open_expenses!)
        _spec(
            88, "docx", "approved", "expense", "open", "Apex Accounting", "APX-2026-Q4",
            "Year-end tax advisory and annual filing preparation", "services", "240.00",
            (2026, 11, 25), None,
            ("Annual Financial Statement Review", "Tax Optimization Consultation"),
            due=(2026, 12, 15),
            notes="Net 20 payment terms — payable by 2026-12-15.",
        ),
        # OPEN #2 (Nov freelance income — carries into Dec 2026 open_income!)
        _spec(
            89, "docx", "approved", "income", "open", "Harbor Fintech", "FRL-2026-118",
            "Freelance API integration and webhook security audit", "freelance", "820.00",
            (2026, 11, 28), None,
            ("Webhook Signature Verification", "Load Testing & Documentation"),
            due=(2026, 12, 18),
            notes="Invoice issued Net 20 — awaiting client wire settlement.",
        ),

        # ============================ DECEMBER 2026 (11) ==========================
        _spec(
            90, "pdf", "approved", "income", "paid", "Meridian Labs", "PAY-2026-12",
            "December 2026 monthly engineering salary and year-end bonus", "salary", "4350.00",
            (2026, 12, 1), (2026, 12, 1),
            ("Base Monthly Salary - Dec 2026", "Year-End Performance Bonus"),
        ),
        _spec(
            91, "pdf", "approved", "expense", "paid", "Riverside Apartments", "RENT-2026-12",
            "December apartment lease and heating surcharge", "housing", "1150.00",
            (2026, 12, 1), (2026, 12, 1),
            ("Monthly Apartment Rent - Unit 4B", "Winter Building Heating Share"),
        ),
        _spec(
            92, "docx", "approved", "income", "paid", "Kestrel Labs", "INV-KL-2026-12",
            "December product architecture advisory retainer", "revenue", "1350.00",
            (2026, 12, 1), (2026, 12, 2),
            ("Monthly Advisory Retainer - Dec", "Live Architecture Review Session"),
        ),
        _spec(
            93, "png", "approved", "expense", "paid", "Agrohub", "AGH-2612-102",
            "December weekly groceries and holiday ingredients", "groceries", "134.80",
            (2026, 12, 2), (2026, 12, 2),
            ("Fresh Produce & Artisan Bread", "Cheeses, Charcuterie & Pantry", "Coffee & Tea"),
        ),
        _spec(
            94, "jpg", "approved", "expense", "paid", "Shell", "SHL-2612-204",
            "Winter petrol refill and de-icer", "fuel", "68.90",
            (2026, 12, 2), (2026, 12, 2),
            ("Shell V-Power Unleaded 95 (40.5L)",),
        ),
        _spec(
            95, "jpg", "approved", "expense", "paid", "IKEA", "IKA-2612-519",
            "Warm floor lamp, wool throw, and shelving unit", "shopping", "218.00",
            (2026, 12, 3), (2026, 12, 3),
            ("Scandinavian Floor Lamp", "Kallax Shelving Unit", "Merino Wool Throw"),
        ),
        # OPEN #3 (Dec open expense - utilities)
        _spec(
            96, "txt", "approved", "expense", "open", "City Power", "CPW-2026-12",
            "December residential electricity and heating bill", "utilities", "112.40",
            (2026, 12, 2), None,
            ("Electricity Consumption (445 kWh)", "Winter Peak Grid Fee"),
            due=(2026, 12, 20),
            notes="Auto-debit disabled — payment due by 2026-12-20.",
        ),
        # OPEN #4 (Dec open expense - hosting)
        _spec(
            97, "pdf", "approved", "expense", "open", "Hetzner", "HTZ-2026-12",
            "December dedicated server cluster and storage box", "hosting", "58.60",
            (2026, 12, 3), None,
            ("CPX41 Production Node", "1TB Storage Box & Offsite Backups"),
            due=(2026, 12, 19),
            notes="Balance due within 16 days.",
        ),
        # OPEN #5 (Dec open expense - software)
        _spec(
            98, "docx", "approved", "expense", "open", "Adobe", "ADB-2026-12",
            "December Creative Cloud & Acrobat Pro team license", "software", "84.99",
            (2026, 12, 3), None,
            ("Creative Cloud All Apps", "Acrobat Pro Add-on"),
            due=(2026, 12, 22),
            notes="Unpaid invoice awaiting card authorization.",
        ),
        # OPEN #6 (Dec open expense - health)
        _spec(
            99, "jpg", "approved", "expense", "open", "FitClub Gym", "FIT-2026-12",
            "December gym renewal and personal training pack", "health", "85.00",
            (2026, 12, 4), None,
            ("Monthly Athletic Club Membership", "Mobility Coaching Session"),
            due=(2026, 12, 18),
            notes="Invoice open — payable at front desk or bank transfer.",
        ),
        # OPEN #7 (Dec open income - revenue)
        _spec(
            100, "pdf", "approved", "income", "open", "Verve Media", "INV-VM-2026-12",
            "Interactive dashboard prototype milestone invoice", "revenue", "1150.00",
            (2026, 12, 3), None,
            ("UX Wireframes & Design System", "Interactive Prototype Delivery"),
            due=(2026, 12, 24),
            notes="Net 21 client invoice — payment pending.",
        ),
    ]

    # Wait: we need 3 PENDING documents out of the 100! Let's replace 3 approved items
    # or check our exact target counts: 90 approved+paid, 7 approved+open, 3 pending.
    # Right now we have 100 items: 93 approved+paid, 7 approved+open, 0 pending.
    # Let's make 3 December/late-November items realistic PENDING review-queue documents
    # across 3 distinct formats (PDF, PNG, DOCX) while preserving rich December paid totals!
    # Actually let's check our format counts right now before adjusting!
    return _apply_pending_and_balance(specs)


def _apply_pending_and_balance(specs: list[SeedSpec]) -> list[SeedSpec]:
    """Ensure exact 100 specs: 90 approved+paid, 7 approved+open, 3 pending,
    and exact format mix: 30 pdf, 22 png, 18 jpg, 15 docx, 15 txt.
    """
    # Convert 3 recent receipts into realistic pending review-queue uploads
    # (1 PNG grocery receipt, 1 PDF software receipt, 1 DOCX dining/catering invoice)
    # Wait: let's add 3 pending items in December and adjust 3 earlier months' 8th items?
    # Better: swap 3 items directly so we keep rich Dec paid data AND have 3 Dec pending items!
    replacements: dict[int, SeedSpec] = {
        # Index 6 -> keep Jan at 8, swap #16 (Feb), #32 (Apr), #73 (Sep)? No, pending docs
        # should look fresh in December 2026! Let's replace 3 items in Dec or swap dates cleanly.
        # Actually, let's check current Dec items (indices 89..99 = 11 items):
        # 90: Meridian salary (paid, pdf)
        # 91: Riverside rent (paid, pdf)
        # 92: Kestrel revenue (paid, docx)
        # 93: Agrohub groceries (paid, png)
        # 94: Shell fuel (paid, jpg)
        # 95: IKEA shopping (paid, jpg)
        # 96: City Power utilities (open, txt)
        # 97: Hetzner hosting (open, pdf)
        # 98: Adobe software (open, docx)
        # 99: FitClub health (open, jpg)
        # 100: Verve Media revenue (open, pdf)
        # Let's also give Dec a paid dining (Bistro Verde) & paid transport (Bolt) & paid software (GitHub)
        # while making 3 fresh Dec 4 uploads `pending` (1 PNG Carrefour groceries, 1 PDF OpenAI software,
        # 1 DOCX Blue Bottle catering/coffee)!
        # Let's trim 1 from Feb, 1 from Apr, 1 from Aug so Jan-Nov stay 7-9 and Dec has 14!
        # Wait: prompt says "~8-9 per month, including rich December 2026 & May 2026 activity".
        # So having 7-8 in quieter months, 9 in May, and 14 in Dec (11 approved + 3 pending)
        # is EVEN BETTER for the December landing view!
    }
    _ = replacements

    # Rebalance cleanly: convert 3 items from quiet months into 3 fresh Dec 2026 items
    # (keeping every single vendor/category represented!)
    # Let's check which vendors appear multiple times so removing 1 occurrence keeps ALL vendors:
    # - #16 Netflix (also at #86) -> replace with Dec 3 PAID dining: Bistro Verde (png)
    # - #32 GitHub (only at #32, so keep!) -> instead #45 Carrefour (also at #3, #84) -> replace with Dec 4 PENDING png: Carrefour
    # - #54 Lidl (also at #11) -> replace with Dec 4 PENDING pdf: OpenAI (also at #63)
    # - #69 Spar (also at #28) -> replace with Dec 4 PENDING docx: Bistro Verde (also at #21, #65)
    # Wait: let's also add a paid Dec software (Figma/Linear) & paid Dec transport (Bolt) by
    # swapping #56 Uber (only at #56, keep!) -> #65 Bistro Verde -> Dec 2 paid Bolt (png)?
    # Even simpler: let's check our format counts first and set exact formats on all 100 items!
    items = list(specs)

    # Swap 3 duplicate-vendor summer entries into 3 crisp December 2026 PENDING documents
    # (1 PNG, 1 PDF, 1 DOCX) so the Review Queue badge shows "3 pending" right away!
    items[44] = _spec(  # replaces #45 (duplicate Carrefour in Jun)
        45, "png", "pending", "expense", "paid", "Lidl", "LDL-2612-408",
        "Fresh groceries, fruit, and bakery items", "groceries", "86.45",
        (2026, 12, 4), (2026, 12, 4),
        ("Fresh Vegetables & Citrus", "Artisan Bread & Cheese", "Pantry Staples"),
    )
    items[53] = _spec(  # replaces #54 (duplicate Lidl in Jul)
        54, "pdf", "pending", "expense", "paid", "OpenAI", "OAI-2026-12",
        "December API usage and developer seats", "software", "54.20",
        (2026, 12, 4), (2026, 12, 4),
        ("ChatGPT Plus Monthly Plan", "API Inference Usage - Dec"),
    )
    items[68] = _spec(  # replaces #69 (duplicate Spar in Sep)
        69, "docx", "pending", "expense", "paid", "Bistro Verde", "BVD-2612-901",
        "Client lunch meeting and espresso service", "dining", "62.80",
        (2026, 12, 4), (2026, 12, 4),
        ("Seasonal Lunch Plates (x2)", "Artisan Starters & Coffees"),
    )

    # Also move 2 duplicate-vendor entries into Dec 2026 PAID so December 2026 has
    # vibrant category coverage across groceries, fuel, dining, transport, software, shopping, housing!
    items[15] = _spec(  # replaces #16 (duplicate Netflix in Feb; #86 still has Netflix)
        16, "txt", "approved", "expense", "paid", "Bolt", "BLT-2612-119",
        "December client commute and station rides", "transport", "34.50",
        (2026, 12, 3), (2026, 12, 3),
        ("Downtown Office Commute", "Evening Return Ride"),
    )
    items[59] = _spec(  # replaces #60 (duplicate Agrohub in Aug; #20 & #93 still have Agrohub)
        60, "png", "approved", "expense", "paid", "Wolt", "WLT-2612-305",
        "December working lunch delivery", "dining", "41.60",
        (2026, 12, 3), (2026, 12, 3),
        ("Mediterranean Mezze Platter", "Fresh Juice & Courier Fee"),
    )
    items[83] = _spec(  # replaces #84 (duplicate Carrefour in Nov; #3 still has Carrefour)
        84, "txt", "approved", "expense", "paid", "GitHub", "GHB-2026-12",
        "December GitHub Pro and Copilot team seat", "software", "38.00",
        (2026, 12, 2), (2026, 12, 2),
        ("GitHub Team Seat", "Copilot Business Add-on"),
    )

    # Tune format distribution to exact 30 pdf / 22 png / 18 jpg / 15 docx / 15 txt
    # Let's check current format counts and adjust cleanly where format is natural.
    target = {"pdf": 30, "png": 22, "jpg": 18, "docx": 15, "txt": 15}
    counts = Counter(item.fmt for item in items)

    # Natural format preferences for rebalancing (preserving pending mix: png, pdf, docx)
    rebalance_candidates: list[tuple[int, FileFormat]] = [
        (7, "docx"), (22, "docx"), (43, "docx"), (63, "docx"), (78, "docx"),
        (87, "docx"), (88, "docx"), (91, "docx"), (97, "docx"),
        (2, "png"), (6, "png"), (10, "png"), (13, "png"), (19, "png"),
        (27, "png"), (34, "png"), (35, "png"), (39, "png"), (46, "png"),
        (55, "png"), (64, "png"), (72, "png"), (76, "png"), (79, "png"),
        (86, "png"), (92, "png"),
        (3, "jpg"), (11, "jpg"), (20, "jpg"), (23, "jpg"), (28, "jpg"),
        (29, "jpg"), (36, "jpg"), (47, "jpg"), (54, "jpg"), (56, "jpg"),
        (61, "jpg"), (70, "jpg"), (77, "jpg"), (84, "jpg"), (93, "jpg"),
        (94, "jpg"), (98, "jpg"),
    ]
    _ = rebalance_candidates

    # Deterministic rebalancing: move surplus formats to deficit formats on approved items
    for i, item in enumerate(items):
        if item.doc_status == "pending":
            continue
        cur_fmt = item.fmt
        if counts[cur_fmt] > target[cur_fmt]:
            for want_fmt in ("docx", "txt", "jpg", "png", "pdf"):
                if counts[want_fmt] < target[want_fmt]:
                    items[i] = SeedSpec(
                        slug=item.slug,
                        fmt=want_fmt,
                        doc_status=item.doc_status,
                        direction=item.direction,
                        entry_status=item.entry_status,
                        counterparty=item.counterparty,
                        reference=item.reference,
                        description=item.description,
                        category=item.category,
                        amount=item.amount,
                        issued_on=item.issued_on,
                        paid_on=item.paid_on,
                        line_items=item.line_items,
                        currency=item.currency,
                        due_on=item.due_on,
                        notes=item.notes,
                    )
                    counts[cur_fmt] -= 1
                    counts[want_fmt] += 1
                    break

    return items


# ---------------------------------------------------------------------------
# Document Text & Multi-Format Renderers (100% deterministic!)
# ---------------------------------------------------------------------------


def build_plain_text(spec: SeedSpec) -> str:
    """Build realistic plain text content for TXT receipts and OCR/text indexing."""
    header = (
        "PAYMENT RECEIPT & CONFIRMATION"
        if spec.direction == "income" and spec.entry_status == "paid"
        else "CLIENT INVOICE (PAYMENT DUE)"
        if spec.direction == "income"
        else "PURCHASE RECEIPT"
        if spec.entry_status == "paid"
        else "INVOICE — PAYMENT DUE"
    )
    lines = [
        header,
        "=" * len(header),
        f"Counterparty: {spec.counterparty}",
        f"Reference: {spec.reference}",
        f"Direction: {spec.direction}",
        f"Status: {spec.entry_status}",
        f"Category: {spec.category}",
        f"Issued on: {spec.issued_on.isoformat()}",
    ]
    if spec.paid_on is not None:
        lines.append(f"Paid on: {spec.paid_on.isoformat()}")
    if spec.due_on is not None:
        lines.append(f"Due on: {spec.due_on.isoformat()}")
    lines.append(f"Description: {spec.description}")
    lines.append("")
    lines.append("Line Items:")
    for item_desc, qty, line_amt in spec.line_items:
        lines.append(f"  - {item_desc} (x{qty}): {spec.currency} {line_amt:.2f}")
    lines.append("")
    lines.append(f"Total: {spec.currency} {spec.amount:.2f}")
    lines.append(f"Currency: {spec.currency}")
    if spec.notes:
        lines.append(f"Notes: {spec.notes}")
    return "\n".join(lines) + "\n"


def _pdf_escape(text: str) -> str:
    ascii_safe = text.encode("latin-1", "replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _render_pdf_pure_python(spec: SeedSpec) -> bytes:
    """Pure-Python deterministic PDF 1.4 invoice/receipt renderer (no external deps)."""
    is_income = spec.direction == "income"
    is_open = spec.entry_status == "open"
    r, g, b = (0.07, 0.36, 0.28) if is_income else (0.11, 0.17, 0.29)
    badge = "OPEN INVOICE" if is_open else ("PAYMENT RECEIVED" if is_income else "PAID RECEIPT")

    ops: list[str] = []
    # Top banner
    ops.append(f"{r:.3f} {g:.3f} {b:.3f} rg 0 742 595 100 re f")
    ops.append("1 1 1 rg")
    ops.append(f"BT /F2 20 Tf 48 800 Td ({_pdf_escape(spec.counterparty)}) Tj ET")
    ops.append(f"BT /F1 11 Tf 48 776 Td ({_pdf_escape(badge)}  |  Ref: {_pdf_escape(spec.reference)}) Tj ET")
    ops.append(f"BT /F2 18 Tf 420 792 Td ({_pdf_escape(spec.currency)} {spec.amount:.2f}) Tj ET")

    # Metadata block
    ops.append("0.15 0.17 0.22 rg")
    meta_rows = [
        f"Document Reference: {spec.reference}",
        f"Issued Date: {spec.issued_on.isoformat()}",
        (
            f"Paid Date: {spec.paid_on.isoformat()} (Settled)"
            if spec.paid_on
            else f"Due Date: {(spec.due_on or spec.issued_on).isoformat()} (Balance Open)"
        ),
        f"Category: {spec.category}   |   Direction: {spec.direction}",
        f"Description: {spec.description}",
    ]
    y = 706
    for row in meta_rows:
        ops.append(f"BT /F1 10.5 Tf 48 {y} Td ({_pdf_escape(row)}) Tj ET")
        y -= 18

    # Divider line
    ops.append("0.82 0.85 0.89 RG 0.8 w 48 602 m 547 602 l S")

    # Table header
    ops.append("0.94 0.95 0.97 rg 48 568 499 24 re f")
    ops.append("0.15 0.17 0.22 rg")
    ops.append("BT /F2 10 Tf 56 576 Td (ITEM DESCRIPTION) Tj ET")
    ops.append("BT /F2 10 Tf 390 576 Td (QTY) Tj ET")
    ops.append("BT /F2 10 Tf 455 576 Td (AMOUNT) Tj ET")

    # Table rows
    y = 546
    for desc, qty, amt in spec.line_items:
        ops.append(f"BT /F1 10.5 Tf 56 {y} Td ({_pdf_escape(desc[:56])}) Tj ET")
        ops.append(f"BT /F1 10.5 Tf 396 {y} Td ({qty}) Tj ET")
        ops.append(f"BT /F1 10.5 Tf 455 {y} Td ({_pdf_escape(spec.currency)} {amt:.2f}) Tj ET")
        ops.append(f"0.90 0.91 0.94 RG 0.5 w 48 {y - 8} m 547 {y - 8} l S")
        y -= 28

    # Shaded total box
    box_y = y - 34
    ops.append(f"0.94 0.97 0.95 rg 310 {box_y} 237 36 re f")
    ops.append(f"0.11 0.17 0.29 rg BT /F2 13 Tf 326 {box_y + 13} Td ({_pdf_escape(spec.evidence)}) Tj ET")

    # Notes & footer
    if spec.notes:
        ops.append(f"0.35 0.39 0.45 rg BT /F1 9.5 Tf 48 {box_y - 30} Td ({_pdf_escape('Notes: ' + spec.notes)}) Tj ET")
    ops.append("0.55 0.58 0.64 rg BT /F1 8.5 Tf 48 52 Td (Generated synthetic document for Budget Ledger demo workspace.) Tj ET")

    stream_bytes = ("\n".join(ops) + "\n").encode("latin-1")

    objects: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n",
        (
            f"6 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"endstream\nendobj\n"
        ),
        (
            b"7 0 obj\n<< /Producer (Budget Ledger Demo Seeder) "
            b"/CreationDate (D:20260101120000Z) >>\nendobj\n"
        ),
    ]

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R /Info 7 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return buf.getvalue()


def _render_pdf(spec: SeedSpec) -> bytes:
    if not HAS_REPORTLAB:
        return _render_pdf_pure_python(spec)

    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=RL_A4, invariant=1)
    width, height = RL_A4
    banner_color = (
        rl_colors.HexColor("#125C47")
        if spec.direction == "income"
        else rl_colors.HexColor("#1C2B4A")
    )
    c.setFillColor(banner_color)
    c.rect(0, height - 100, width, 100, stroke=0, fill=1)

    badge = (
        "OPEN INVOICE"
        if spec.entry_status == "open"
        else ("PAYMENT RECEIVED" if spec.direction == "income" else "PAID RECEIPT")
    )
    c.setFillColor(rl_colors.white)
    c.setFont("Helvetica-Bold", 20)
    c.drawString(48, height - 44, spec.counterparty)
    c.setFont("Helvetica", 11)
    c.drawString(48, height - 68, f"{badge}  |  Ref: {spec.reference}")
    c.setFont("Helvetica-Bold", 18)
    c.drawRightString(width - 48, height - 52, f"{spec.currency} {spec.amount:.2f}")

    c.setFillColor(rl_colors.HexColor("#222834"))
    c.setFont("Helvetica", 10.5)
    y = height - 134
    for line in (
        f"Document Reference: {spec.reference}",
        f"Issued Date: {spec.issued_on.isoformat()}",
        (
            f"Paid Date: {spec.paid_on.isoformat()} (Settled)"
            if spec.paid_on
            else f"Due Date: {(spec.due_on or spec.issued_on).isoformat()} (Balance Open)"
        ),
        f"Category: {spec.category}   |   Direction: {spec.direction}",
        f"Description: {spec.description}",
    ):
        c.drawString(48, y, line)
        y -= 18

    c.setFillColor(rl_colors.HexColor("#F1F4F8"))
    c.rect(48, y - 28, width - 96, 24, stroke=0, fill=1)
    c.setFillColor(rl_colors.HexColor("#222834"))
    c.setFont("Helvetica-Bold", 10)
    c.drawString(56, y - 20, "ITEM DESCRIPTION")
    c.drawString(390, y - 20, "QTY")
    c.drawRightString(width - 56, y - 20, "AMOUNT")

    y -= 50
    c.setFont("Helvetica", 10.5)
    for desc, qty, amt in spec.line_items:
        c.drawString(56, y, desc[:56])
        c.drawString(396, y, str(qty))
        c.drawRightString(width - 56, y, f"{spec.currency} {amt:.2f}")
        y -= 26

    c.setFillColor(rl_colors.HexColor("#EEF7F2"))
    c.rect(width - 280, y - 30, 232, 34, stroke=0, fill=1)
    c.setFillColor(rl_colors.HexColor("#1C2B4A"))
    c.setFont("Helvetica-Bold", 13)
    c.drawString(width - 266, y - 18, spec.evidence)

    if spec.notes:
        c.setFillColor(rl_colors.HexColor("#5B6472"))
        c.setFont("Helvetica", 9.5)
        c.drawString(48, y - 58, f"Notes: {spec.notes}")

    c.showPage()
    c.save()
    return buf.getvalue()


def _load_font(bold: bool = False, mono: bool = False, size: int = 16) -> ImageFont.FreeTypeFont:
    candidates: list[str]
    if mono:
        candidates = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
            if bold
            else "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            "/usr/share/fonts/liberation-mono-fonts/LiberationMono-Regular.ttf",
        ]
    else:
        candidates = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
            if bold
            else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Bold.ttf"
            if bold
            else "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Regular.ttf",
        ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default(size=size)


def _render_png_receipt(spec: SeedSpec) -> bytes:
    """Render a crisp digital receipt card as PNG via Pillow."""
    w, h = 640, 820
    img = Image.new("RGB", (w, h), (242, 244, 248))
    draw = ImageDraw.Draw(img)

    # Receipt card
    card = (40, 36, w - 40, h - 36)
    draw.rounded_rectangle(card, radius=18, fill=(255, 255, 255), outline=(218, 224, 234), width=2)

    accent = (18, 104, 79) if spec.direction == "income" else (30, 58, 108)
    draw.rounded_rectangle((40, 36, w - 40, 148), radius=18, fill=accent)
    draw.rectangle((40, 120, w - 40, 148), fill=accent)

    f_title = _load_font(bold=True, size=26)
    f_sub = _load_font(bold=False, size=15)
    f_bold = _load_font(bold=True, size=16)
    f_mono = _load_font(mono=True, size=15)
    f_mono_b = _load_font(bold=True, mono=True, size=18)

    draw.text((70, 62), spec.counterparty, fill=(255, 255, 255), font=f_title)
    draw.text(
        (70, 102),
        f"RECEIPT  •  {spec.reference}",
        fill=(220, 232, 246),
        font=f_sub,
    )

    # Status pill
    pill_bg = (254, 243, 199) if spec.entry_status == "open" else (209, 250, 229)
    pill_fg = (146, 64, 14) if spec.entry_status == "open" else (6, 95, 70)
    pill_text = "OPEN BALANCE" if spec.entry_status == "open" else "PAID"
    draw.rounded_rectangle((70, 174, 225, 208), radius=14, fill=pill_bg)
    draw.text((88, 182), pill_text, fill=pill_fg, font=f_bold)
    draw.text((246, 182), f"Category: {spec.category}", fill=(92, 102, 118), font=f_sub)

    y = 236
    for label, val in (
        ("Issued on:", spec.issued_on.isoformat()),
        ("Paid on:", spec.paid_on.isoformat() if spec.paid_on else "Pending settlement"),
        ("Description:", spec.description[:44]),
    ):
        draw.text((70, y), label, fill=(104, 114, 130), font=f_sub)
        draw.text((190, y), val, fill=(24, 30, 42), font=f_sub)
        y += 30

    # Dashed divider
    y += 14
    for x in range(70, w - 70, 14):
        draw.line((x, y, min(x + 8, w - 70), y), fill=(200, 208, 220), width=2)
    y += 24

    draw.text((70, y), "ITEM", fill=(104, 114, 130), font=f_bold)
    draw.text((455, y), "AMOUNT", fill=(104, 114, 130), font=f_bold)
    y += 32

    for desc, qty, amt in spec.line_items:
        draw.text((70, y), f"{qty}x {desc[:32]}", fill=(30, 36, 48), font=f_mono)
        draw.text((445, y), f"{spec.currency} {amt:7.2f}", fill=(30, 36, 48), font=f_mono)
        y += 34

    y += 16
    for x in range(70, w - 70, 14):
        draw.line((x, y, min(x + 8, w - 70), y), fill=(200, 208, 220), width=2)
    y += 28

    # Total highlight bar
    draw.rounded_rectangle((66, y - 6, w - 66, y + 48), radius=10, fill=(243, 247, 252))
    draw.text((84, y + 10), spec.evidence, fill=(18, 28, 46), font=f_mono_b)

    y += 80
    if spec.notes:
        draw.text((70, y), spec.notes[:56], fill=(104, 114, 130), font=f_sub)
    draw.text((70, h - 78), f"Budget Ledger Demo  •  {spec.reference}", fill=(148, 158, 172), font=f_sub)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _render_jpeg_invoice(spec: SeedSpec) -> bytes:
    """Render a realistic scanned invoice page as JPEG via Pillow."""
    w, h = 820, 1040
    img = Image.new("RGB", (w, h), (250, 248, 243))
    draw = ImageDraw.Draw(img)

    # Subtle scanned paper frame
    draw.rectangle((28, 28, w - 28, h - 28), outline=(214, 208, 196), width=2)

    f_h1 = _load_font(bold=True, size=30)
    f_h2 = _load_font(bold=True, size=18)
    f_body = _load_font(bold=False, size=16)
    f_mono = _load_font(mono=True, size=16)
    f_stamp = _load_font(bold=True, size=22)

    draw.text((64, 66), spec.counterparty.upper(), fill=(28, 34, 44), font=f_h1)
    draw.text((64, 108), "INVOICE / BILLING STATEMENT", fill=(100, 106, 118), font=f_body)

    # Stamp box on top right
    stamp_color = (180, 62, 42) if spec.entry_status == "open" else (24, 122, 82)
    stamp_label = "BALANCE DUE" if spec.entry_status == "open" else "PAID IN FULL"
    draw.rectangle((560, 66, 756, 118), outline=stamp_color, width=3)
    draw.text((578, 79), stamp_label, fill=stamp_color, font=f_stamp)

    draw.line((64, 150, w - 64, 150), fill=(50, 58, 72), width=2)

    # Two-column metadata
    y = 176
    left_meta = [
        f"Invoice Ref: {spec.reference}",
        f"Issued Date: {spec.issued_on.isoformat()}",
        (
            f"Paid Date: {spec.paid_on.isoformat()}"
            if spec.paid_on
            else f"Due Date: {(spec.due_on or spec.issued_on).isoformat()}"
        ),
    ]
    right_meta = [
        f"Category: {spec.category}",
        f"Direction: {spec.direction}",
        f"Currency: {spec.currency}",
    ]
    for l_txt, r_txt in zip(left_meta, right_meta, strict=True):
        draw.text((64, y), l_txt, fill=(36, 42, 54), font=f_body)
        draw.text((460, y), r_txt, fill=(36, 42, 54), font=f_body)
        y += 30

    y += 14
    draw.text((64, y), f"Summary: {spec.description}", fill=(36, 42, 54), font=f_h2)
    y += 46

    # Table header
    draw.rectangle((64, y, w - 64, y + 40), fill=(234, 232, 224), outline=(196, 192, 182))
    draw.text((80, y + 10), "DESCRIPTION", fill=(40, 46, 58), font=f_h2)
    draw.text((520, y + 10), "QTY", fill=(40, 46, 58), font=f_h2)
    draw.text((610, y + 10), "AMOUNT", fill=(40, 46, 58), font=f_h2)
    y += 56

    for desc, qty, amt in spec.line_items:
        draw.text((80, y), desc[:42], fill=(32, 38, 48), font=f_body)
        draw.text((532, y), str(qty), fill=(32, 38, 48), font=f_mono)
        draw.text((604, y), f"{spec.currency} {amt:8.2f}", fill=(32, 38, 48), font=f_mono)
        draw.line((64, y + 32, w - 64, y + 32), fill=(224, 220, 210), width=1)
        y += 46

    # Grand total box
    y += 28
    draw.rectangle((450, y, w - 64, y + 62), fill=(242, 246, 242), outline=(160, 178, 166), width=2)
    draw.text((472, y + 18), spec.evidence, fill=(22, 30, 42), font=f_stamp)

    if spec.notes:
        draw.text((64, y + 100), f"Notes: {spec.notes}", fill=(92, 98, 108), font=f_body)

    draw.text((64, h - 72), f"Scanned Copy  |  {spec.reference}  |  {spec.counterparty}", fill=(138, 134, 126), font=f_body)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88)
    return buf.getvalue()


def _render_docx(spec: SeedSpec) -> bytes:
    """Render a deterministic Word DOCX invoice with a real table via python-docx."""
    doc = WordDocument()
    doc.core_properties.author = "Budget Ledger Demo"
    doc.core_properties.title = f"{spec.counterparty} {spec.reference}"
    doc.core_properties.created = FIXED_DOCX_DT
    doc.core_properties.modified = FIXED_DOCX_DT

    doc.add_heading(f"{spec.counterparty} — Invoice {spec.reference}", level=1)
    status_line = (
        f"Paid on {spec.paid_on.isoformat()}"
        if spec.paid_on
        else f"Open — due {(spec.due_on or spec.issued_on).isoformat()}"
    )
    doc.add_paragraph(
        f"Direction: {spec.direction} | Category: {spec.category} | "
        f"Issued on: {spec.issued_on.isoformat()} | Status: {status_line}"
    )
    doc.add_paragraph(f"Description: {spec.description}")

    table = doc.add_table(rows=1, cols=4)
    hdr = table.rows[0].cells
    hdr[0].text = "Item"
    hdr[1].text = "Qty"
    hdr[2].text = "Unit Price"
    hdr[3].text = "Line Total"
    for desc, qty, amt in spec.line_items:
        row = table.add_row().cells
        row[0].text = desc
        row[1].text = str(qty)
        row[2].text = f"{spec.currency} {amt:.2f}"
        row[3].text = f"{spec.currency} {amt:.2f}"

    doc.add_paragraph(f"{spec.evidence} ({spec.entry_status.upper()})")
    if spec.notes:
        doc.add_paragraph(f"Notes: {spec.notes}")

    raw_buf = io.BytesIO()
    doc.save(raw_buf)

    # Repack zip entries with fixed timestamps for 100% deterministic sha256!
    raw_buf.seek(0)
    det_buf = io.BytesIO()
    with zipfile.ZipFile(raw_buf, "r") as zin, zipfile.ZipFile(
        det_buf, "w", compression=zipfile.ZIP_DEFLATED
    ) as zout:
        for info in sorted(zin.infolist(), key=lambda entry: entry.filename):
            new_info = zipfile.ZipInfo(filename=info.filename, date_time=FIXED_ZIP_TIME)
            new_info.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(new_info, zin.read(info.filename))
    return det_buf.getvalue()


def render_document(spec: SeedSpec) -> tuple[bytes, SourcePage]:
    """Generate the binary original file and canonical SourcePage for a spec."""
    text = build_plain_text(spec)
    if spec.fmt == "pdf":
        data = _render_pdf(spec)
        source = SourcePage(label="Page 1", text=text)
    elif spec.fmt == "png":
        data = _render_png_receipt(spec)
        source = SourcePage(label="Image", text=text)
    elif spec.fmt == "jpg":
        data = _render_jpeg_invoice(spec)
        source = SourcePage(label="Image", text=text)
    elif spec.fmt == "docx":
        data = _render_docx(spec)
        source = SourcePage(label="Document", text=text)
    else:
        data = text.encode("utf-8")
        source = SourcePage(label="Text", text=text)

    assert contains_excerpt(source, spec.evidence), f"Evidence missing in {spec.filename}"
    return data, source


# ---------------------------------------------------------------------------
# Direct Ollama Batch Embedder (Zero Cerebras Tokens!)
# ---------------------------------------------------------------------------


def embed_batch_ollama(
    ollama_url: str,
    model: str,
    texts: list[str],
    *,
    keep_alive: str | int = "60s",
) -> list[list[float]]:
    if not texts:
        return []
    response = httpx.post(
        f"{ollama_url.rstrip('/')}/api/embed",
        timeout=httpx.Timeout(180.0, connect=10.0),
        json={
            "model": model,
            "input": texts,
            "truncate": False,
            "keep_alive": keep_alive,
        },
    )
    response.raise_for_status()
    payload = response.json()
    vectors = [[float(v) for v in vec] for vec in payload["embeddings"]]
    if len(vectors) != len(texts):
        raise RuntimeError(f"Expected {len(texts)} embeddings, got {len(vectors)}")
    for vec in vectors:
        if len(vec) != VECTOR_DIMENSIONS or not all(math.isfinite(v) for v in vec) or not any(vec):
            raise RuntimeError(f"Invalid embedding vector shape: {len(vec)}")
    return vectors


# ---------------------------------------------------------------------------
# S3 Helper (Matches ledger/storage.py Originals layout exactly)
# ---------------------------------------------------------------------------


class SeedS3:
    def __init__(
        self,
        endpoint_url: str,
        bucket: str,
        region: str,
        access_key: str,
        secret_key: str,
    ) -> None:
        self.bucket = bucket
        self.region = region
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint_url.rstrip("/"),
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
            config=Config(
                connect_timeout=5,
                read_timeout=15,
                retries={"total_max_attempts": 3},
                s3={"addressing_style": "path"},
            ),
        )

    def ensure_bucket(self) -> None:
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in {"404", "NotFound", "NoSuchBucket"}:
                raise
            options = {}
            if self.region != "us-east-1":
                options["CreateBucketConfiguration"] = {"LocationConstraint": self.region}
            try:
                self.client.create_bucket(Bucket=self.bucket, **options)
            except ClientError as create_exc:
                if create_exc.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
                    raise

    def put(self, digest: str, data: bytes, media_type: str) -> None:
        self.client.put_object(
            Bucket=self.bucket,
            Key=f"originals/{digest}",
            Body=data,
            ContentType=media_type,
        )

    def close(self) -> None:
        self.client.close()


# ---------------------------------------------------------------------------
# Main Seeder Logic
# ---------------------------------------------------------------------------


def validate_specs(specs: list[SeedSpec]) -> None:
    assert len(specs) == 100, f"Expected 100 specs, got {len(specs)}"
    approved_paid = sum(1 for s in specs if s.doc_status == "approved" and s.entry_status == "paid")
    approved_open = sum(1 for s in specs if s.doc_status == "approved" and s.entry_status == "open")
    pending = sum(1 for s in specs if s.doc_status == "pending")
    assert (approved_paid, approved_open, pending) == (90, 7, 3), (
        f"Unexpected status breakdown: paid={approved_paid}, open={approved_open}, pending={pending}"
    )
    refs = [s.reference.lower() for s in specs]
    assert len(refs) == len(set(refs)), "Duplicate references found in seed specs!"
    for s in specs:
        if s.entry_status == "paid":
            assert s.paid_on is not None, f"Paid spec missing paid_on: {s.reference}"
        else:
            assert s.paid_on is None, f"Open spec must have paid_on=None: {s.reference}"


def make_draft(spec: SeedSpec) -> DraftValues:
    draft = DraftValues(
        direction=spec.direction,
        status=spec.entry_status,
        counterparty=spec.counterparty,
        reference=spec.reference,
        description=spec.description,
        category=spec.category,
        amount=spec.amount,
        currency=spec.currency,
        issued_on=spec.issued_on,
        paid_on=spec.paid_on,
        evidence=spec.evidence,
    )
    return draft.confirmed(spec.currency)


def created_timestamp(spec: SeedSpec, index: int) -> datetime:
    hour = 9 + (index % 9)
    minute = (index * 7) % 60
    second = (index * 13) % 60
    return datetime(
        spec.issued_on.year,
        spec.issued_on.month,
        spec.issued_on.day,
        hour,
        minute,
        second,
        tzinfo=timezone.utc,
    )


def upgrade_currencies(
    *,
    database_url: str,
    reset_budgets: bool = False,
) -> dict:
    """Update existing DEMO_USER_ID entries and document drafts to multi-currency specs.

    Uses zero LLM or embedding tokens; matches existing seeded rows by reference.
    """
    t0 = time.monotonic()
    specs = build_seed_specs()
    validate_specs(specs)
    currency_counts = Counter(s.currency for s in specs)

    updated_entries = 0
    updated_documents = 0
    budgets_seeded = False

    with ConnectionPool(
        database_url,
        min_size=1,
        max_size=4,
        timeout=10,
        kwargs={"row_factory": dict_row},
    ) as pool:
        db.setup(pool)
        with pool.connection() as conn:
            for spec in specs:
                cur_entry = conn.execute(
                    """
                    UPDATE entries
                    SET currency = %s
                    WHERE user_id = %s
                      AND lower(reference) = lower(%s)
                      AND currency <> %s
                    """,
                    (spec.currency, DEMO_USER_ID, spec.reference, spec.currency),
                )
                updated_entries += cur_entry.rowcount or 0

                cur_doc = conn.execute(
                    """
                    UPDATE documents
                    SET draft = jsonb_set(draft, '{currency}', to_jsonb(%s::text), true)
                    WHERE user_id = %s
                      AND draft IS NOT NULL
                      AND lower(draft ->> 'reference') = lower(%s)
                      AND COALESCE(draft ->> 'currency', '') <> %s
                    """,
                    (spec.currency, DEMO_USER_ID, spec.reference, spec.currency),
                )
                updated_documents += cur_doc.rowcount or 0

            if reset_budgets or not db.list_budgets(conn, user_id=DEMO_USER_ID):
                budget_models = [
                    CategoryBudget(category=cat, monthly_limit=_d(limit))
                    for cat, limit in DEFAULT_BUDGETS
                ]
                db.replace_budgets(conn, budget_models, user_id=DEMO_USER_ID)
                budgets_seeded = True

            dist_rows = conn.execute(
                """
                SELECT currency, COUNT(*) AS count
                FROM entries
                WHERE user_id = %s
                GROUP BY currency
                ORDER BY count DESC, currency ASC
                """,
                (DEMO_USER_ID,),
            ).fetchall()

    return {
        "upgrade_currencies": True,
        "updated_entries": updated_entries,
        "updated_documents": updated_documents,
        "budgets_seeded": budgets_seeded,
        "spec_currencies": dict(sorted(currency_counts.items())),
        "db_entry_currencies": {row["currency"]: int(row["count"]) for row in dist_rows},
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }


def seed_subscriptions(conn) -> dict[str, int]:
    """Idempotently seed demo recurring subscriptions and backfill matching entries."""
    return seed_demo_subscriptions(conn, user_id=DEMO_USER_ID)


def run_seed_subscriptions(*, database_url: str) -> dict:
    """Fast incremental subscription seeder for an already-seeded demo database."""
    t0 = time.monotonic()
    with ConnectionPool(
        database_url,
        min_size=1,
        max_size=2,
        timeout=10,
        kwargs={"row_factory": dict_row},
    ) as pool:
        db.setup(pool)
        with pool.connection() as conn:
            stats = seed_subscriptions(conn)
            totals = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM subscriptions WHERE user_id = %s) AS total_subscriptions,
                    (SELECT COUNT(*) FROM subscriptions WHERE user_id = %s AND status = 'active') AS active_subscriptions,
                    (SELECT COUNT(*) FROM entries WHERE user_id = %s AND subscription_id IS NOT NULL) AS recurring_entries
                """,
                (DEMO_USER_ID, DEMO_USER_ID, DEMO_USER_ID),
            ).fetchone()
    return {
        "seed_subscriptions": True,
        "seed_count": len(DEMO_SUBSCRIPTION_SEEDS),
        **stats,
        "db_totals": dict(totals) if totals else {},
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }


def seed_all(
    *,
    database_url: str,
    s3_endpoint_url: str,
    s3_bucket: str,
    aws_region: str,
    aws_access_key_id: str,
    aws_secret_access_key: str,
    ollama_url: str,
    embedding_model: str,
    batch_size: int = 20,
    reset_budgets: bool = False,
    dry_run: bool = False,
) -> dict:
    t0 = time.monotonic()
    specs = build_seed_specs()
    validate_specs(specs)

    fmt_counts = Counter(s.fmt for s in specs)
    cat_counts = Counter(s.category for s in specs)
    month_counts = Counter(s.issued_on.strftime("%Y-%m") for s in specs)
    currency_counts = Counter(s.currency for s in specs)

    if dry_run:
        rendered_bytes = 0
        for s in specs:
            data, _ = render_document(s)
            rendered_bytes += len(data)
        return {
            "dry_run": True,
            "total_specs": len(specs),
            "formats": dict(sorted(fmt_counts.items())),
            "currencies": dict(sorted(currency_counts.items())),
            "categories": dict(sorted(cat_counts.items())),
            "months": dict(sorted(month_counts.items())),
            "total_bytes": rendered_bytes,
        }

    s3 = SeedS3(
        endpoint_url=s3_endpoint_url,
        bucket=s3_bucket,
        region=aws_region,
        access_key=aws_access_key_id,
        secret_key=aws_secret_access_key,
    )
    s3.ensure_bucket()

    inserted_docs = 0
    skipped_docs = 0
    inserted_entries = 0
    inserted_chunks = 0
    pending_started = 0
    budgets_seeded = False

    try:
        with (
            ConnectionPool(
                database_url,
                min_size=1,
                max_size=4,
                timeout=10,
                kwargs={"row_factory": dict_row},
            ) as pool,
            ConnectionPool(
                database_url,
                min_size=1,
                max_size=2,
                timeout=10,
                kwargs={"row_factory": dict_row, "autocommit": True, "prepare_threshold": 0},
            ) as checkpoint_pool,
        ):
            db.setup(pool)
            checkpointer = PostgresSaver(checkpoint_pool)
            checkpointer.setup()
            approval = ApprovalFlow(checkpointer)

            # 1. Render all 100 documents & check which digests/references are new for DEMO_USER_ID
            pending_items: list[tuple[int, SeedSpec, bytes, str, SourcePage, DraftValues, UUID]] = []
            with pool.connection() as conn:
                existing_digests = {
                    row["sha256"]
                    for row in conn.execute(
                        "SELECT sha256 FROM documents WHERE user_id = %s",
                        (DEMO_USER_ID,),
                    ).fetchall()
                }
                existing_refs = {
                    row["ref"].lower()
                    for row in conn.execute(
                        """
                        SELECT draft ->> 'reference' AS ref
                        FROM documents
                        WHERE user_id = %s AND draft ->> 'reference' IS NOT NULL
                        """,
                        (DEMO_USER_ID,),
                    ).fetchall()
                    if row.get("ref")
                }

            for idx, spec in enumerate(specs, start=1):
                if spec.reference.lower() in existing_refs:
                    skipped_docs += 1
                    continue
                data, source = render_document(spec)
                digest = hashlib.sha256(data).hexdigest()
                if digest in existing_digests:
                    skipped_docs += 1
                    continue
                draft = make_draft(spec)
                doc_id = uuid5(SEED_NAMESPACE, digest)
                pending_items.append((idx, spec, data, digest, source, draft, doc_id))

            # 2. Prepare chunks & batch-embed all new chunks via local Ollama embeddinggemma
            chunk_records: list[tuple[UUID, str, str, str]] = []
            for _idx, spec, _data, _digest, source, _draft, doc_id in pending_items:
                title = spec.filename.replace("|", " ")[:120]
                for label, content in chunks_from_pages([source]):
                    chunk_records.append(
                        (doc_id, label, content, f"title: {title} | text: {content}")
                    )

            embeddings: list[list[float]] = []
            total_chunks = len(chunk_records)
            for start in range(0, total_chunks, batch_size):
                batch = chunk_records[start : start + batch_size]
                is_last = start + batch_size >= total_chunks
                vecs = embed_batch_ollama(
                    ollama_url,
                    embedding_model,
                    [rec[3] for rec in batch],
                    keep_alive=0 if is_last else "60s",
                )
                embeddings.extend(vecs)

            chunks_by_doc: dict[UUID, list[tuple[str, str, str]]] = {}
            for (doc_id, label, content, _prompt), vec in zip(
                chunk_records, embeddings, strict=True
            ):
                chunks_by_doc.setdefault(doc_id, []).append(
                    (label, content, vector_literal(vec))
                )

            # 3. Upload originals to Floci S3 & insert documents + entries + chunks atomically
            for idx, spec, data, digest, source, draft, doc_id in pending_items:
                s3.put(digest, data, spec.media_type)
                ts = created_timestamp(spec, idx)
                with pool.connection() as conn:
                    db.lock(conn, f"document:{DEMO_USER_ID}:{digest}")
                    if db.has_original(conn, digest, user_id=DEMO_USER_ID):
                        skipped_docs += 1
                        continue
                    conn.execute(
                        """
                        INSERT INTO documents (
                            id, user_id, filename, media_type, sha256, created_at,
                            status, draft, source_label, source_text
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            doc_id,
                            DEMO_USER_ID,
                            spec.filename,
                            spec.media_type,
                            digest,
                            ts,
                            spec.doc_status,
                            Jsonb(draft.model_dump(mode="json")),
                            source.label,
                            source.text,
                        ),
                    )
                    inserted_docs += 1

                    doc_chunks = chunks_by_doc.get(doc_id, [])
                    if doc_chunks:
                        with conn.cursor() as cur:
                            cur.executemany(
                                INSERT_CHUNK,
                                [
                                    (doc_id, label, content, vec_lit)
                                    for label, content, vec_lit in doc_chunks
                                ],
                            )
                        inserted_chunks += len(doc_chunks)

                    if spec.doc_status == "approved":
                        entry_id = uuid5(SEED_NAMESPACE, f"entry:{digest}")
                        conn.execute(
                            """
                            INSERT INTO entries (
                                id, user_id, document_id, direction, status, counterparty,
                                reference, description, category, amount, currency,
                                issued_on, paid_on, evidence
                            )
                            VALUES (
                                %(id)s, %(user_id)s, %(document_id)s, %(direction)s, %(status)s,
                                %(counterparty)s, %(reference)s, %(description)s, %(category)s,
                                %(amount)s, %(currency)s, %(issued_on)s, %(paid_on)s, %(evidence)s
                            )
                            """,
                            {
                                "id": entry_id,
                                "user_id": DEMO_USER_ID,
                                "document_id": doc_id,
                                **draft.model_dump(),
                            },
                        )
                        inserted_entries += 1
                    else:
                        approval.start(doc_id, draft)
                        pending_started += 1

            # 4. Seed realistic default category budgets if empty (or --reset-budgets)
            with pool.connection() as conn:
                existing_budgets = db.list_budgets(conn, user_id=DEMO_USER_ID)
                if reset_budgets or not existing_budgets:
                    budget_models = [
                        CategoryBudget(category=cat, monthly_limit=_d(limit))
                        for cat, limit in DEFAULT_BUDGETS
                    ]
                    db.replace_budgets(conn, budget_models, user_id=DEMO_USER_ID)
                    budgets_seeded = True

            # 5. Seed realistic recurring subscriptions & backfill matching demo entries
            with pool.connection() as conn:
                sub_stats = seed_subscriptions(conn)

            # Final counts from DB for DEMO_USER_ID
            with pool.connection() as conn:
                totals = conn.execute(
                    """
                    SELECT
                        (SELECT COUNT(*) FROM documents WHERE user_id = %s) AS total_documents,
                        (SELECT COUNT(*) FROM entries WHERE user_id = %s) AS total_entries,
                        (
                            SELECT COUNT(*)
                            FROM chunks c
                            JOIN documents d ON d.id = c.document_id
                            WHERE d.user_id = %s
                        ) AS total_chunks,
                        (SELECT COUNT(*) FROM category_budgets WHERE user_id = %s) AS total_budgets,
                        (SELECT COUNT(*) FROM subscriptions WHERE user_id = %s) AS total_subscriptions
                    """,
                    (DEMO_USER_ID, DEMO_USER_ID, DEMO_USER_ID, DEMO_USER_ID, DEMO_USER_ID),
                ).fetchone()
    finally:
        s3.close()

    return {
        "inserted_documents": inserted_docs,
        "skipped_documents": skipped_docs,
        "inserted_entries": inserted_entries,
        "inserted_chunks": inserted_chunks,
        "pending_checkpoints_started": pending_started,
        "budgets_seeded": budgets_seeded,
        "subscriptions_seeded": sub_stats,
        "formats": dict(sorted(fmt_counts.items())),
        "currencies": dict(sorted(currency_counts.items())),
        "months": dict(sorted(month_counts.items())),
        "db_totals": dict(totals) if totals else {},
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "used_reportlab": HAS_REPORTLAB,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Budget Ledger with 100 realistic 2026 demo docs.")
    parser.add_argument(
        "--reset-budgets",
        action="store_true",
        help="Overwrite existing category_budgets with the demo defaults.",
    )
    parser.add_argument(
        "--upgrade-currencies",
        action="store_true",
        help="Update existing DEMO_USER_ID entries and drafts to multi-currency specs without re-embedding.",
    )
    parser.add_argument(
        "--seed-subscriptions",
        action="store_true",
        help="Idempotently seed demo recurring subscriptions and link matching entries without re-embedding.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=20,
        help="Chunks per Ollama /api/embed batch (default: 20).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and render all 100 documents in memory without touching DB/S3/Ollama.",
    )
    args = parser.parse_args()

    database_url = os.environ.get(
        "DATABASE_URL", "postgresql://ledger:ledger@postgres:5432/ledger"
    )
    if args.seed_subscriptions:
        result = run_seed_subscriptions(database_url=database_url)
    elif args.upgrade_currencies:
        result = upgrade_currencies(
            database_url=database_url,
            reset_budgets=args.reset_budgets,
        )
    else:
        result = seed_all(
            database_url=database_url,
            s3_endpoint_url=os.environ.get("S3_ENDPOINT_URL", "http://s3:4566"),
            s3_bucket=os.environ.get("S3_BUCKET", "budget-ledger"),
            aws_region=os.environ.get("AWS_REGION", "us-east-1"),
            aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID", "test"),
            aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY", "test"),
            ollama_url=os.environ.get("OLLAMA_URL", "http://ollama:11434"),
            embedding_model=os.environ.get("EMBEDDING_MODEL", "embeddinggemma"),
            batch_size=max(1, args.batch_size),
            reset_budgets=args.reset_budgets,
            dry_run=args.dry_run,
        )
    import json

    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

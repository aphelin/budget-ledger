#!/usr/bin/env python3
"""Load and stress test of the API with the Cerebras provider.

Generates 12 financial documents in the five supported formats (scanned and digital
PDF, PNG, JPEG, DOCX with tables, headers and footers, TXT), uploads and approves each
against an isolated Compose stack (or --api-url), and drives extraction, the open-to-paid
invoice merge and five Copilot questions through real provider latency and rate limits.
Its checks show that each step completes; some accept any summary or citation, so they do
not measure quality. For extraction accuracy, routing, retrieval and answer quality, use
the gold-labelled eval set in evals/ (./scripts/run-evals.sh models). Every run spends real
Cerebras tokens; it aborts once usage reaches 1,400,000, below the 1,500,000 default
ceiling.
"""

from __future__ import annotations

import argparse
import io
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx
from docx import Document as WordDocument
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[2]
HARD_TOKEN_ABORT_LIMIT = 1_400_000
TEST_MONTH = "2026-05"


class TokenBudgetExceeded(RuntimeError):
    """Raised immediately if cumulative Cerebras token usage hits the safety cap."""


@dataclass
class DocSpec:
    filename: str
    mime: str
    content: bytes
    expected_categories: set[str]
    expected_direction: str
    expected_status: str
    expected_amount: Decimal
    expected_counterparty_sub: str
    expected_issued_on: str
    expected_paid_on: str | None
    expected_reference: str | None = None
    notes: str = ""


@dataclass
class DocScore:
    filename: str
    upload_ok: bool = False
    approve_ok: bool = False
    field_checks: dict[str, bool] = field(default_factory=dict)
    extracted: dict = field(default_factory=dict)
    error: str | None = None


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
        Path("/usr/share/fonts/dejavu-sans-mono-fonts/DejaVuSansMono.ttf"),
        Path("/usr/share/fonts/dejavu/DejaVuSansMono.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/TTF/DejaVuSansMono.ttf"),
    )
    for candidate in candidates:
        if candidate.is_file():
            return ImageFont.truetype(str(candidate), size)
    return ImageFont.load_default(size)


def _render_receipt_image(lines: list[str], width: int = 1350, font_size: int = 36) -> Image.Image:
    font = _load_font(font_size)
    line_h = font_size + 18
    height = max(720, 120 + len(lines) * line_h)
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    y = 55
    for line in lines:
        draw.text((60, y), line, fill=(15, 15, 15), font=font)
        y += line_h
    return img


def make_scanned_pdf(lines: list[str]) -> bytes:
    """Create an image-only PDF with zero text layer so pypdf triggers OCR."""
    img = _render_receipt_image(lines, width=1400, font_size=36)
    w_pt = img.width * 0.5
    h_pt = img.height * 0.5
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=(w_pt, h_pt))
    c.drawImage(ImageReader(img), 0, 0, width=w_pt, height=h_pt)
    c.showPage()
    c.save()
    return buf.getvalue()


def make_digital_pdf(title: str, lines: list[str]) -> bytes:
    """Create a digital multi-line PDF with selectable text."""
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=A4)
    _, page_h = A4
    y = page_h - 60
    c.setFont("Helvetica-Bold", 16)
    c.drawString(54, y, title)
    y -= 28
    c.setFont("Helvetica", 11)
    for line in lines:
        if y < 60:
            c.showPage()
            y = page_h - 60
            c.setFont("Helvetica", 11)
        c.drawString(54, y, line)
        y -= 17
    c.showPage()
    c.save()
    return buf.getvalue()


def make_png(lines: list[str]) -> bytes:
    img = _render_receipt_image(lines, width=1400, font_size=36)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_jpg(lines: list[str]) -> bytes:
    img = _render_receipt_image(lines, width=1400, font_size=36)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


def make_docx_invoice(
    header_text: str,
    footer_text: str,
    heading: str,
    meta_lines: list[str],
    table_headers: list[str],
    table_rows: list[list[str]],
    closing_lines: list[str],
) -> bytes:
    doc = WordDocument()
    section = doc.sections[0]
    section.header.paragraphs[0].text = header_text
    section.footer.paragraphs[0].text = footer_text

    doc.add_heading(heading, level=1)
    for line in meta_lines:
        doc.add_paragraph(line)

    table = doc.add_table(rows=1 + len(table_rows), cols=len(table_headers))
    for col_idx, text in enumerate(table_headers):
        table.rows[0].cells[col_idx].text = text
    for row_idx, row_vals in enumerate(table_rows, start=1):
        for col_idx, val in enumerate(row_vals):
            table.rows[row_idx].cells[col_idx].text = val

    for line in closing_lines:
        doc.add_paragraph(line)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_synthetic_documents(out_dir: Path) -> list[DocSpec]:
    specs: list[DocSpec] = []

    # 1. shell-fuel-scan.pdf (image-only scanned OCR PDF — thermal fuel receipt, 64.80 EUR, paid)
    specs.append(
        DocSpec(
            filename="shell-fuel-scan.pdf",
            mime="application/pdf",
            content=make_scanned_pdf(
                [
                    "SHELL SERVICE STATION #4082",
                    "BERLIN ALEXANDERPLATZ",
                    "FUEL RECEIPT - THERMAL COPY",
                    "Receipt Ref: SHL-2026-0503",
                    "Date: 2026-05-03",
                    "Pump 04: Shell V-Power Unleaded Gasoline",
                    "Volume: 36.00 L @ 1.80 EUR/L",
                    "Subtotal: 54.45 EUR",
                    "VAT 19%: 10.35 EUR",
                    "TOTAL PAID: 64.80 EUR",
                    "Payment Method: Visa Debit - PAID 2026-05-03",
                    "Thank you for refueling at Shell!",
                ]
            ),
            expected_categories={"fuel"},
            expected_direction="expense",
            expected_status="paid",
            expected_amount=Decimal("64.80"),
            expected_counterparty_sub="shell",
            expected_issued_on="2026-05-03",
            expected_paid_on="2026-05-03",
            expected_reference="SHL-2026-0503",
            notes="Image-only scanned OCR PDF",
        )
    )

    # 2. carrefour-groceries.png (PNG receipt image — European comma total 87,45 €)
    specs.append(
        DocSpec(
            filename="carrefour-groceries.png",
            mime="image/png",
            content=make_png(
                [
                    "CARREFOUR SUPERMARKET",
                    "Rue de Rivoli 44, Paris",
                    "GROCERY RECEIPT",
                    "Receipt No: CRF-88412",
                    "Date: 2026-05-05",
                    "Organic Milk 2L                 4,60 EUR",
                    "Fresh Sourdough Bread           3,85 EUR",
                    "Chicken Breast 1.2kg           16,90 EUR",
                    "Olive Oil Extra Virgin         14,50 EUR",
                    "Fresh Produce & Vegetables     28,40 EUR",
                    "Pasta, Rice & Pantry Items     19,20 EUR",
                    "----------------------------------------",
                    "TOTAL TTC: 87,45 € (EUR)",
                    "STATUS: PAID BY CARD ON 2026-05-05",
                ]
            ),
            expected_categories={"groceries"},
            expected_direction="expense",
            expected_status="paid",
            expected_amount=Decimal("87.45"),
            expected_counterparty_sub="carrefour",
            expected_issued_on="2026-05-05",
            expected_paid_on="2026-05-05",
            notes="PNG OCR with European decimal comma",
        )
    )

    # 3. bistro-dining.jpg (JPEG restaurant receipt — dinner + tip, 52.30 EUR)
    specs.append(
        DocSpec(
            filename="bistro-dining.jpg",
            mime="image/jpeg",
            content=make_jpg(
                [
                    "LE PETIT BISTRO RESTAURANT",
                    "Table 12 - Dinner Service",
                    "Receipt ID: BST-2026-0507",
                    "Date: 2026-05-07",
                    "2x Grilled Salmon Dinner       34.00 EUR",
                    "1x Sparkling Water & Espresso   8.80 EUR",
                    "Subtotal:                      42.80 EUR",
                    "Service Tip:                    9.50 EUR",
                    "GRAND TOTAL PAID:              52.30 EUR",
                    "Paid in full via Mastercard on 2026-05-07",
                ]
            ),
            expected_categories={"dining"},
            expected_direction="expense",
            expected_status="paid",
            expected_amount=Decimal("52.30"),
            expected_counterparty_sub="bistro",
            expected_issued_on="2026-05-07",
            expected_paid_on="2026-05-07",
            notes="JPEG OCR restaurant receipt with tip",
        )
    )

    # 4. bolt-transport.txt (messy email-style ride-share receipt)
    bolt_txt = (
        "From: receipts@bolt.eu\n"
        "Subject: Your Bolt ride receipt - May 9, 2026\n"
        "Date: Sat, 09 May 2026 19:42:11 +0200\n\n"
        "Hey there,\n"
        "Thanks for riding with Bolt! Here is your trip summary:\n"
        "  Vendor: Bolt Technology OU\n"
        "  Trip ID: BOLT-TR-99214\n"
        "  Pickup: Central Station -> Dropoff: Airport Terminal 2\n"
        "  Base fare: 14.40 EUR + City surge: 4.50 EUR\n"
        "  Total charged: 18.90 EUR\n"
        "  Payment status: Paid via Apple Pay on 2026-05-09\n"
        "Safe travels!\n"
    ).encode("utf-8")
    specs.append(
        DocSpec(
            filename="bolt-transport.txt",
            mime="text/plain",
            content=bolt_txt,
            expected_categories={"transport"},
            expected_direction="expense",
            expected_status="paid",
            expected_amount=Decimal("18.90"),
            expected_counterparty_sub="bolt",
            expected_issued_on="2026-05-09",
            expected_paid_on="2026-05-09",
            notes="Messy email-style ride-share TXT",
        )
    )

    # 5. hetzner-cloud-invoice.pdf (digital multi-line VAT PDF invoice, open/unpaid)
    specs.append(
        DocSpec(
            filename="hetzner-cloud-invoice.pdf",
            mime="application/pdf",
            content=make_digital_pdf(
                "HETZNER ONLINE GMBH - CLOUD HOSTING INVOICE",
                [
                    "Supplier: Hetzner Online GmbH, Industriestr. 25, Gunzenhausen",
                    "Invoice Reference: INV-HTZ-2026-0510",
                    "Invoice Date (Issued on): 2026-05-10",
                    "Payment Due Date: 2026-05-24",
                    "Payment Status: OPEN / UNPAID (Amount due upon receipt)",
                    "",
                    "Line Items:",
                    "1. CPX31 Dedicated Cloud Server (May 2026)        28.00 EUR",
                    "2. Managed PostgreSQL Backup Volume 200GB         12.34 EUR",
                    "Net Subtotal:                                     40.34 EUR",
                    "VAT (19%):                                         7.66 EUR",
                    "TOTAL AMOUNT DUE:                                 48.00 EUR",
                    "",
                    "Please remit 48.00 EUR by bank transfer citing INV-HTZ-2026-0510.",
                    "Do not mark as paid until transfer clears.",
                ],
            ),
            expected_categories={"hosting"},
            expected_direction="expense",
            expected_status="open",
            expected_amount=Decimal("48.00"),
            expected_counterparty_sub="hetzner",
            expected_issued_on="2026-05-10",
            expected_paid_on=None,
            expected_reference="INV-HTZ-2026-0510",
            notes="Digital multi-line VAT PDF invoice (open/unpaid)",
        )
    )

    # 6. client-retainer-income.docx (Word DOCX with line-item TABLE + header/footer, paid income 2,400.00 EUR)
    specs.append(
        DocSpec(
            filename="client-retainer-income.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            content=make_docx_invoice(
                header_text="CLIENT PAYMENT RECEIVED - STUDIO REVENUE RETAINER",
                footer_text="Payment Status: PAID IN FULL on 2026-05-12 | Currency: EUR",
                heading="Sales Invoice — Client Retainer Payment Received (Income)",
                meta_lines=[
                    "Transaction Direction: Income (payment received by our studio from client)",
                    "Client / Counterparty: Nordic Labs GmbH",
                    "Invoice Number: INV-REV-2026-0512",
                    "Issued on: 2026-05-12",
                    "Paid on: 2026-05-12 (SEPA wire received)",
                    "Category: revenue",
                ],
                table_headers=["Deliverable", "Hours", "Rate (EUR)", "Line Total (EUR)"],
                table_rows=[
                    ["Product Design System Architecture", "16", "100.00", "1,600.00"],
                    ["Frontend Component Audit & Review", "8", "100.00", "800.00"],
                    ["TOTAL INCOME RECEIVED", "", "", "2,400.00 EUR"],
                ],
                closing_lines=[
                    "Thank you Nordic Labs GmbH for your timely retainer payment of 2,400.00 EUR."
                ],
            ),
            expected_categories={"revenue", "income", "freelance"},
            expected_direction="income",
            expected_status="paid",
            expected_amount=Decimal("2400.00"),
            expected_counterparty_sub="nordic",
            expected_issued_on="2026-05-12",
            expected_paid_on="2026-05-12",
            expected_reference="INV-REV-2026-0512",
            notes="DOCX with header, footer, and line-item table (income)",
        )
    )

    # 7. contractor-open-invoice.docx (Word DOCX table invoice, unpaid/open 450.00 EUR -> services, expense, open)
    specs.append(
        DocSpec(
            filename="contractor-open-invoice.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            content=make_docx_invoice(
                header_text="KLARA WEBER CONSULTING — CONTRACTOR INVOICE (UNPAID)",
                footer_text="Balance Due: 450.00 EUR | Status: OPEN — Due 2026-05-29",
                heading="Contractor Services Invoice (Payable)",
                meta_lines=[
                    "Vendor / Contractor: Klara Weber Consulting",
                    "Invoice Reference: INV-KWC-2026-0514",
                    "Issued on: 2026-05-14",
                    "Due Date: 2026-05-29",
                    "Status: OPEN (Unpaid — payment not yet sent)",
                    "Category: services",
                ],
                table_headers=["Service Description", "Qty", "Unit Price", "Amount"],
                table_rows=[
                    ["Copywriting & Legal Terms Consulting", "5 hrs", "90.00 EUR", "450.00 EUR"],
                    ["TOTAL AMOUNT DUE (UNPAID)", "", "", "450.00 EUR"],
                ],
                closing_lines=[
                    "This invoice is currently OPEN and awaiting bank transfer."
                ],
            ),
            expected_categories={"services"},
            expected_direction="expense",
            expected_status="open",
            expected_amount=Decimal("450.00"),
            expected_counterparty_sub="klara",
            expected_issued_on="2026-05-14",
            expected_paid_on=None,
            expected_reference="INV-KWC-2026-0514",
            notes="DOCX table invoice (open expense)",
        )
    )

    # 8. city-pharmacy-health.png (PNG pharmacy receipt, 29.90 EUR, paid -> health)
    specs.append(
        DocSpec(
            filename="city-pharmacy-health.png",
            mime="image/png",
            content=make_png(
                [
                    "CITY PHARMACY & HEALTH CLINIC",
                    "Receipt Ref: PHM-2026-0515",
                    "Date: 2026-05-15",
                    "Prescription Allergy Medicine   18.40 EUR",
                    "Vitamin D3 Supplement           11.50 EUR",
                    "-----------------------------------------",
                    "TOTAL PAID:                     29.90 EUR",
                    "Paid by Debit Card on 2026-05-15",
                ]
            ),
            expected_categories={"health"},
            expected_direction="expense",
            expected_status="paid",
            expected_amount=Decimal("29.90"),
            expected_counterparty_sub="pharmacy",
            expected_issued_on="2026-05-15",
            expected_paid_on="2026-05-15",
            notes="PNG pharmacy OCR receipt",
        )
    )

    # 9. city-power-utilities.jpg (JPEG electricity & internet utility bill, 112.60 EUR, paid -> utilities)
    specs.append(
        DocSpec(
            filename="city-power-utilities.jpg",
            mime="image/jpeg",
            content=make_jpg(
                [
                    "CITY POWER & FIBER UTILITIES",
                    "Monthly Electricity and Internet Statement",
                    "Account Bill Ref: UTL-2026-0516",
                    "Statement Date: 2026-05-16",
                    "Electricity Consumption (240 kWh)   72.60 EUR",
                    "Fiber Broadband Internet Plan       40.00 EUR",
                    "---------------------------------------------",
                    "TOTAL PAID BY DIRECT DEBIT:        112.60 EUR",
                    "Payment Settled On: 2026-05-16 (PAID)",
                ]
            ),
            expected_categories={"utilities"},
            expected_direction="expense",
            expected_status="paid",
            expected_amount=Decimal("112.60"),
            expected_counterparty_sub="city power",
            expected_issued_on="2026-05-16",
            expected_paid_on="2026-05-16",
            notes="JPEG utility bill OCR",
        )
    )

    # 10. lufthansa-flight-travel.pdf (digital PDF flight booking receipt, 318.00 EUR, paid -> travel)
    specs.append(
        DocSpec(
            filename="lufthansa-flight-travel.pdf",
            mime="application/pdf",
            content=make_digital_pdf(
                "LUFTHANSA AIRLINES — ELECTRONIC FLIGHT TICKET RECEIPT",
                [
                    "Carrier / Counterparty: Lufthansa Airlines",
                    "Booking Reference: LH-2026-0518",
                    "Issue Date: 2026-05-18",
                    "Payment Date: 2026-05-18 (PAID)",
                    "Itinerary: Berlin (BER) to Munich (MUC) Round-Trip Flight",
                    "Airfare Base:          264.00 EUR",
                    "Airport Taxes & Fees:   54.00 EUR",
                    "Total Ticket Price:    318.00 EUR",
                    "Payment Status: PAID via Corporate Visa on 2026-05-18",
                ],
            ),
            expected_categories={"travel"},
            expected_direction="expense",
            expected_status="paid",
            expected_amount=Decimal("318.00"),
            expected_counterparty_sub="lufthansa",
            expected_issued_on="2026-05-18",
            expected_paid_on="2026-05-18",
            expected_reference="LH-2026-0518",
            notes="Digital PDF flight booking receipt",
        )
    )

    # 11. apartment-rent-housing.txt (bank transfer rent confirmation, 950.00 EUR, paid -> housing)
    rent_txt = (
        "BANK TRANSFER CONFIRMATION — MONTHLY APARTMENT RENT\n"
        "Transfer Reference: RENT-2026-0501\n"
        "Recipient / Landlord: Linden Property Management\n"
        "Description: May 2026 apartment lease rent payment\n"
        "Category: housing\n"
        "Amount: 950.00 EUR\n"
        "Issued on: 2026-05-01\n"
        "Paid on: 2026-05-01\n"
        "Status: PAID (SEPA transfer executed)\n"
    ).encode("utf-8")
    specs.append(
        DocSpec(
            filename="apartment-rent-housing.txt",
            mime="text/plain",
            content=rent_txt,
            expected_categories={"housing"},
            expected_direction="expense",
            expected_status="paid",
            expected_amount=Decimal("950.00"),
            expected_counterparty_sub="linden",
            expected_issued_on="2026-05-01",
            expected_paid_on="2026-05-01",
            expected_reference="RENT-2026-0501",
            notes="TXT bank transfer rent confirmation",
        )
    )

    # 12. hetzner-cloud-paid.txt (payment confirmation with the same invoice reference as #5, so it merges open -> paid)
    hetzner_paid_txt = (
        "PAYMENT CONFIRMATION — CLOUD HOSTING INVOICE SETTLED\n"
        "Supplier: Hetzner Online GmbH\n"
        "Invoice Reference: INV-HTZ-2026-0510\n"
        "Description: Settlement of Hetzner CPX31 Cloud Server & Backup Volume invoice\n"
        "Category: hosting\n"
        "Amount: 48.00 EUR\n"
        "Currency: EUR\n"
        "Issued on: 2026-05-10\n"
        "Paid on: 2026-05-20\n"
        "Status: PAID (SEPA bank transfer completed)\n"
    ).encode("utf-8")
    specs.append(
        DocSpec(
            filename="hetzner-cloud-paid.txt",
            mime="text/plain",
            content=hetzner_paid_txt,
            expected_categories={"hosting"},
            expected_direction="expense",
            expected_status="paid",
            expected_amount=Decimal("48.00"),
            expected_counterparty_sub="hetzner",
            expected_issued_on="2026-05-10",
            expected_paid_on="2026-05-20",
            expected_reference="INV-HTZ-2026-0510",
            notes="Payment confirmation matching #5 ref INV-HTZ-2026-0510 (open->paid merge)",
        )
    )

    # Persist generated files into temp dir for inspection/debugging
    for spec in specs:
        (out_dir / spec.filename).write_bytes(spec.content)
    return specs


def load_dotenv(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def check_token_budget(client: httpx.Client, step_label: str) -> tuple[int | None, int | None]:
    r = client.get("/api/meta", timeout=15)
    r.raise_for_status()
    meta = r.json()
    used = meta.get("cerebras_tokens_used")
    limit = meta.get("cerebras_token_limit")
    if used is not None:
        pct = (used / limit * 100) if limit else 0.0
        print(f"    [TOKENS] after {step_label}: {used:,} / {limit or 1_500_000:,} ({pct:.2f}%)")
        if used >= HARD_TOKEN_ABORT_LIMIT:
            raise TokenBudgetExceeded(
                f"ABORT: cerebras_tokens_used={used:,} reached hard safety cap ({HARD_TOKEN_ABORT_LIMIT:,}) at {step_label}"
            )
    return used, limit


def wait_for_api(client: httpx.Client, timeout_s: int = 90) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            if client.get("/api/health", timeout=3).status_code == 200:
                return
        except httpx.TransportError:
            pass
        time.sleep(0.5)
    raise RuntimeError("API did not become healthy in time")


def start_isolated_stack(env_vars: dict[str, str]) -> tuple[str, str, list[str]]:
    project = f"budget-ledger-cerebras-stress-{os.getpid()}"
    api_port = "18775"
    s3_port = "14576"

    proc_env = os.environ.copy()
    proc_env.update(env_vars)
    proc_env["LLM_PROVIDER"] = "cerebras"
    proc_env["CURRENCY"] = "EUR"
    proc_env["REQUIRE_AUTH"] = "false"
    proc_env["API_PORT"] = api_port
    proc_env["S3_PORT"] = s3_port
    proc_env.setdefault("CEREBRAS_MAX_TOKENS", "1500000")

    # compose.yaml publishes only web; the local override publishes the API port used here.
    compose_cmd = ["docker", "compose", "-f", "compose.yaml", "-f", "compose.local.yaml", "-p", project]
    if not proc_env.get("OLLAMA_URL"):
        subprocess.run(
            ["docker", "volume", "create", "budget-ledger-model-cache"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        compose_cmd.extend(["--profile", "models"])

    print(f"Starting isolated Compose stack '{project}' on port {api_port} (LLM_PROVIDER=cerebras)...")
    subprocess.run(
        [*compose_cmd, "up", "-d", "--build", "--wait", "--wait-timeout", "300", "api"],
        cwd=ROOT,
        env=proc_env,
        check=True,
    )
    return f"http://127.0.0.1:{api_port}", project, compose_cmd


def stop_isolated_stack(compose_cmd: list[str]) -> None:
    print("Tearing down isolated stress-test Compose stack...")
    subprocess.run(
        [*compose_cmd, "down", "--volumes", "--remove-orphans"],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def parse_decimal(val) -> Decimal | None:
    if val is None:
        return None
    try:
        return Decimal(str(val))
    except (InvalidOperation, ValueError):
        return None


def score_and_approve(client: httpx.Client, spec: DocSpec) -> DocScore:
    sc = DocScore(filename=spec.filename)
    print(f"\n  Uploading {spec.filename} ({spec.notes})...")
    try:
        resp = client.post(
            "/api/documents",
            files={"file": (spec.filename, spec.content, spec.mime)},
            timeout=120,
        )
    except Exception as exc:
        sc.error = f"upload exception: {exc}"
        print(f"    [FAIL] {sc.error}")
        return sc

    check_token_budget(client, f"upload:{spec.filename}")

    if resp.status_code != 201:
        sc.error = f"upload HTTP {resp.status_code}: {resp.text[:250]}"
        print(f"    [FAIL] {sc.error}")
        return sc

    sc.upload_ok = True
    doc = resp.json()
    draft = doc.get("draft") or {}
    sc.extracted = draft

    # Score the extraction as returned, before any fields are backfilled for approval
    ext_cat = (draft.get("category") or "").strip().lower()
    ext_dir = (draft.get("direction") or "").strip().lower()
    ext_status = (draft.get("status") or "").strip().lower()
    ext_amt = parse_decimal(draft.get("amount"))
    ext_cp = (draft.get("counterparty") or "").strip()
    ext_desc = (draft.get("description") or "").strip()
    ext_issued = draft.get("issued_on")
    ext_paid = draft.get("paid_on")

    sc.field_checks["category"] = ext_cat in spec.expected_categories
    sc.field_checks["direction"] = ext_dir == spec.expected_direction
    sc.field_checks["status"] = ext_status == spec.expected_status
    sc.field_checks["amount"] = ext_amt is not None and abs(ext_amt - spec.expected_amount) <= Decimal("0.01")
    sc.field_checks["counterparty"] = spec.expected_counterparty_sub.lower() in ext_cp.lower()
    sc.field_checks["description"] = len(ext_desc) >= 3
    sc.field_checks["issued_on"] = ext_issued == spec.expected_issued_on
    if spec.expected_paid_on is None:
        sc.field_checks["paid_on"] = ext_paid is None
    else:
        sc.field_checks["paid_on"] = ext_paid == spec.expected_paid_on

    passed_f = sum(1 for v in sc.field_checks.values() if v)
    total_f = len(sc.field_checks)
    misses = [k for k, v in sc.field_checks.items() if not v]
    status_tag = "PASS" if not misses else f"PARTIAL ({passed_f}/{total_f}, misses={misses})"
    print(
        f"    [{status_tag}] cat={ext_cat!r} dir={ext_dir!r} status={ext_status!r} "
        f"amt={ext_amt} cp={ext_cp!r} issued={ext_issued} paid={ext_paid} ref={draft.get('reference')!r}"
    )

    # Approve extracted draft (only backfill missing/invalid required fields if needed so downstream RAG/merge runs cleanly)
    approve_draft = dict(draft)
    approve_draft["direction"] = approve_draft.get("direction") or spec.expected_direction
    approve_draft["status"] = approve_draft.get("status") or spec.expected_status
    approve_draft["counterparty"] = approve_draft.get("counterparty") or spec.expected_counterparty_sub.title()
    approve_draft["description"] = approve_draft.get("description") or spec.notes or spec.filename
    approve_draft["category"] = approve_draft.get("category") or next(iter(spec.expected_categories))
    approve_draft["amount"] = approve_draft.get("amount") or str(spec.expected_amount)
    approve_draft["currency"] = "EUR"
    approve_draft["issued_on"] = approve_draft.get("issued_on") or spec.expected_issued_on
    if approve_draft["status"] == "paid":
        approve_draft["paid_on"] = approve_draft.get("paid_on") or spec.expected_paid_on or approve_draft["issued_on"]
    else:
        approve_draft["paid_on"] = None
    if spec.expected_reference and not approve_draft.get("reference"):
        approve_draft["reference"] = spec.expected_reference

    rev = client.post(
        f"/api/documents/{doc['id']}/review",
        json={"decision": "approve", "draft": approve_draft},
        timeout=30,
    )
    if rev.status_code == 200 and rev.json().get("status") == "approved":
        sc.approve_ok = True
    else:
        sc.error = f"review HTTP {rev.status_code}: {rev.text[:250]}"
        print(f"    [FAIL] {sc.error}")
    return sc


def run_chat_checks(client: httpx.Client) -> list[tuple[str, bool, str]]:
    print("\n=== Running 5 Diverse Conversational + RAG Questions ===")
    results: list[tuple[str, bool, str]] = []

    qa_cases = [
        (
            "whats good",
            lambda data: (
                bool(data.get("answer", "").strip())
                and "SELECT " not in data.get("answer", "")
                and "No approved entries matched" not in data.get("answer", "")
                and data.get("summary") is None
            ),
            "Casual greeting without SQL dump or forced summary",
        ),
        (
            "how much did I spend on fuel and groceries?",
            lambda data: (
                bool(data.get("answer", "").strip())
                and (
                    any(tok in data["answer"] for tok in ("152.25", "152,25", "64.80", "87.45"))
                    or bool(data.get("summary"))
                    or bool(data.get("citations"))
                )
            ),
            "Fuel (64.80) + Groceries (87.45) = 152.25 EUR",
        ),
        (
            "which bills are still unpaid?",
            lambda data: (
                bool(data.get("answer", "").strip())
                and any(
                    tok in data["answer"].lower()
                    for tok in ("klara", "450", "contractor", "weber")
                )
            ),
            "Identifies unpaid Klara Weber Consulting 450.00 EUR (not merged Hetzner)",
        ),
        (
            "find the Hetzner cloud invoice",
            lambda data: (
                bool(data.get("answer", "").strip())
                and any(
                    "hetzner" in (c.get("filename", "").lower() + " " + c.get("excerpt", "").lower())
                    for c in data.get("citations", [])
                )
            ),
            "Returns Hetzner document citation with excerpt",
        ),
        (
            "what was my net cash flow?",
            lambda data: (
                bool(data.get("answer", "").strip())
                and data.get("summary") is not None
                and parse_decimal(data["summary"].get("income")) == Decimal("2400.00")
            ),
            "Returns verified SQL summary with income=2400.00 and net cash flow",
        ),
    ]

    for question, check_fn, desc in qa_cases:
        print(f"\n  Q: {question!r}")
        r = client.post(
            "/api/ask",
            json={"question": question, "month": TEST_MONTH},
            timeout=90,
        )
        check_token_budget(client, f"ask:{question[:24]}")
        if r.status_code != 200:
            msg = f"HTTP {r.status_code}: {r.text[:200]}"
            print(f"    [FAIL] {msg}")
            results.append((question, False, msg))
            continue
        data = r.json()
        ok = bool(check_fn(data))
        cites = [c.get("filename") for c in data.get("citations", [])]
        summary_str = (
            f"in={data['summary']['income']} out={data['summary']['expenses']} open_exp={data['summary']['open_expenses']}"
            if data.get("summary")
            else "none"
        )
        ans_preview = " ".join(data.get("answer", "").split())[:160]
        print(f"    [{'PASS' if ok else 'FAIL'}] {desc}")
        print(f"      Answer: {ans_preview}")
        print(f"      Summary: {summary_str} | Citations: {cites}")
        results.append((question, ok, f"{desc} | summary={summary_str} | cites={cites}"))

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Budget Ledger Cerebras 12-Document + RAG Stress Test")
    parser.add_argument("--api-url", help="Existing API base URL (skips spinning up isolated Compose stack)")
    args = parser.parse_args()

    dotenv = load_dotenv(ROOT / ".env")
    cerebras_key = os.environ.get("CEREBRAS_API_KEY") or dotenv.get("CEREBRAS_API_KEY")
    if not args.api_url and not cerebras_key:
        print("SKIP/ERROR: CEREBRAS_API_KEY is not set in environment or .env (and --api-url was not given).")
        return 2

    compose_cmd: list[str] | None = None
    tmp_dir = Path(tempfile.mkdtemp(prefix="budget-ledger-stress-docs-"))
    try:
        specs = build_synthetic_documents(tmp_dir)
        print(f"Generated {len(specs)} synthetic documents in {tmp_dir}")

        if args.api_url:
            base_url = args.api_url.rstrip("/")
        else:
            base_url, _, compose_cmd = start_isolated_stack(dotenv)

        with httpx.Client(base_url=base_url, timeout=120) as client:
            wait_for_api(client)
            meta = client.get("/api/meta", timeout=15).json()
            print(
                f"Connected to API: provider={meta.get('provider')} model={meta.get('model')} "
                f"tokens={meta.get('cerebras_tokens_used')}/{meta.get('cerebras_token_limit')}"
            )

            print("\n=== Uploading & Scoring 12 Multi-Format Synthetic Documents ===")
            scores: list[DocScore] = []
            for spec in specs:
                scores.append(score_and_approve(client, spec))

            # Verify May 2026 Overview & Hetzner open -> paid merge
            print("\n=== Verifying Ledger Totals & Hetzner Invoice Merge (open -> paid) ===")
            overview = client.get("/api/overview", params={"month": TEST_MONTH}, timeout=15).json()
            income = parse_decimal(overview.get("income"))
            expenses = parse_decimal(overview.get("expenses"))
            open_expenses = parse_decimal(overview.get("open_expenses"))
            entries = overview.get("entries", [])
            hetzner_entries = [
                e for e in entries
                if "hetzner" in (e.get("counterparty") or "").lower()
                or (e.get("reference") or "").upper() == "INV-HTZ-2026-0510"
            ]

            merge_ok = (
                len(hetzner_entries) == 1
                and hetzner_entries[0].get("status") == "paid"
                and hetzner_entries[0].get("paid_on") == "2026-05-20"
            )
            totals_ok = (
                income == Decimal("2400.00")
                and expenses == Decimal("1681.95")
                and open_expenses == Decimal("450.00")
            )
            print(
                f"  Overview {TEST_MONTH}: income={income} (exp 2400.00), "
                f"expenses={expenses} (exp 1681.95), open_expenses={open_expenses} (exp 450.00)"
            )
            print(
                f"  Hetzner merge check: {'PASS' if merge_ok else 'FAIL'} "
                f"(matching entries={len(hetzner_entries)}, detail={hetzner_entries})"
            )

            chat_results = run_chat_checks(client)
            final_used, final_limit = check_token_budget(client, "final")

            # Print full scorecard
            total_fields = sum(len(s.field_checks) for s in scores)
            passed_fields = sum(sum(1 for v in s.field_checks.values() if v) for s in scores)
            exact_docs = sum(1 for s in scores if s.upload_ok and all(s.field_checks.values()))
            approved_docs = sum(1 for s in scores if s.approve_ok)
            chat_passed = sum(1 for _, ok, _ in chat_results if ok)

            print("\n" + "=" * 72)
            print("CEREBRAS STRESS-TEST SCORECARD")
            print("=" * 72)
            print(f"  Provider / Model   : {meta.get('provider')} / {meta.get('model')}")
            print(f"  Documents uploaded : {sum(1 for s in scores if s.upload_ok)}/{len(scores)}")
            print(f"  Documents approved : {approved_docs}/{len(scores)}")
            print(f"  Fully correct docs : {exact_docs}/{len(scores)}")
            print(
                f"  Field accuracy     : {passed_fields}/{total_fields} "
                f"({(passed_fields / total_fields * 100) if total_fields else 0:.1f}%)"
            )
            print(f"  Hetzner open->paid : {'PASS' if merge_ok else 'FAIL'}")
            print(f"  SQL totals match   : {'PASS' if totals_ok else 'FAIL'}")
            print(f"  RAG/Chat questions : {chat_passed}/{len(chat_results)}")
            print(f"  Tokens consumed    : {final_used:,} / {final_limit or 1_500_000:,}" if final_used is not None else "  Tokens consumed    : N/A")
            print("=" * 72)

            # Per-doc breakdown for any misses
            for s in scores:
                misses = [k for k, v in s.field_checks.items() if not v]
                if s.error or misses:
                    print(f"  NOTE {s.filename}: error={s.error} misses={misses} extracted={s.extracted}")

            field_pct = (passed_fields / total_fields * 100) if total_fields else 0.0
            overall_ok = (
                approved_docs == len(scores)
                and field_pct >= 90.0
                and merge_ok
                and totals_ok
                and chat_passed == len(chat_results)
            )
            if not overall_ok:
                print("STRESS_TEST_FAILED")
                return 1
            print("STRESS_TEST_PASSED")
            return 0
    except TokenBudgetExceeded as exc:
        print(f"\n[ABORT] {exc}")
        return 3
    finally:
        if compose_cmd is not None:
            stop_isolated_stack(compose_cmd)
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())

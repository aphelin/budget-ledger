"""Black-box checks for the same Compose services and routes used by the demo."""

import asyncio
import io
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

import boto3
import httpx
import pytest
from botocore.config import Config
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from playwright.sync_api import expect, sync_playwright
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ROOT / "examples"
MONTH = "2026-05"


def checked(response: httpx.Response, expected: int = 200):
    assert response.status_code == expected, (response.request.url, response.text)
    return response.json()


def send(client: httpx.Client, name: str, data: bytes, mime: str = "text/plain") -> dict:
    return checked(client.post("/api/documents", files={"file": (name, data, mime)}), 201)


def review(client: httpx.Client, doc: dict, decision: str = "approve") -> dict:
    payload = {"decision": decision, "draft": doc["draft"] if decision == "approve" else None}
    return checked(client.post(f"/api/documents/{doc['id']}/review", json=payload))


def total(payload: dict, field: str) -> Decimal:
    return Decimal(str(payload[field]))


def choose_month(page, month: str) -> None:
    year, month_number = (int(part) for part in month.split("-"))
    label = date(year, month_number, 1).strftime("%B %Y")
    page.locator(".month-trigger-btn").first.click()
    picker = page.get_by_role("dialog", name="Select date or month range")
    title = picker.locator(".date-months-panel .date-grid-title")
    while (shown := int(title.inner_text())) != year:
        picker.get_by_role("button", name="Previous year" if shown > year else "Next year").click()
    # Scoped to the grid: the "Recorded" chips share the month cells' accessible names.
    picker.locator(".date-months-grid").get_by_role(
        "button", name=re.compile("^" + re.escape(label))
    ).click()
    picker.get_by_role("button", name="Apply single month", exact=True).click()
    expect(picker).to_be_hidden()


def wait_for_api(client: httpx.Client):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        try:
            if client.get("/api/health", timeout=2).status_code == 200:
                return
        except httpx.TransportError:
            pass
        time.sleep(0.25)
    pytest.fail("API did not become ready")


def restart(*services: str):
    subprocess.run(
        [
            "docker", "compose", "--env-file", "/dev/null", "-p",
            os.environ["CHECK_COMPOSE_PROJECT"], "restart", *services,
        ],
        cwd=ROOT, check=True, capture_output=True, text=True, timeout=45,
    )


def scanned_pdf() -> bytes:
    """Construct a PDF with pixels only, so pypdf cannot extract the receipt text."""
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1430, 810), "white")
    draw = ImageDraw.Draw(image)
    candidates = (
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
        Path("/usr/share/fonts/dejavu-sans-mono-fonts/DejaVuSansMono.ttf"),
        Path("/usr/share/fonts/dejavu/DejaVuSansMono.ttf"),
    )
    font_file = next((candidate for candidate in candidates if candidate.is_file()), None)
    font = ImageFont.truetype(str(font_file), 40) if font_file else ImageFont.load_default(40)
    text = (
        "PAPER SUPPLY RECEIPT\n"
        "Direction: expense\n"
        "Status: paid\n"
        "Counterparty: Birch Paper\n"
        "Reference: INV-PAPER-018\n"
        "Description: Printer paper for studio\n"
        "Category: supplies\n"
        "Amount: 18.50\n"
        "Currency: EUR\n"
        "Issued on: 2026-05-22\n"
        "Paid on: 2026-05-22"
    )
    draw.multiline_text((45, 30), text, fill="black", font=font, spacing=14)
    stream = io.BytesIO()
    canvas = Canvas(stream, pagesize=(715, 405))
    canvas.drawImage(ImageReader(image), 0, 0, width=715, height=405)
    canvas.showPage()
    canvas.save()
    return stream.getvalue()


async def check_mcp(base_url: str, expected: Decimal):
    server = StdioServerParameters(
        command=sys.executable, args=["-m", "ledger.mcp_server"],
        env={"BUDGET_LEDGER_API_URL": base_url},
    )
    async with stdio_client(server) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            tools = await session.list_tools()
            assert [tool.name for tool in tools.tools] == ["summarize_ledger"]
            result = await session.call_tool("summarize_ledger", {"month": MONTH})
    assert not result.isError, result
    assert Decimal(str(result.structuredContent["expenses"])) == expected


def test_fixture_flow():
    base_url = os.environ["BUDGET_LEDGER_TEST_API"]
    with httpx.Client(base_url=base_url, timeout=90) as client:
        wait_for_api(client)
        example = EXAMPLES / "design-tool-receipt.txt"
        original = example.read_bytes()
        draft = send(client, example.name, original)
        assert draft["status"] == "pending"
        assert Decimal(draft["draft"]["amount"]) == Decimal("120")
        assert draft["draft"]["paid_on"] == "2026-05-08"
        assert draft["draft"]["status"] == "paid"
        assert total(checked(client.get("/api/overview", params={"month": MONTH})), "expenses") == 0
        assert client.get(f"/api/documents/{draft['id']}/file").content == original

        bad = {**draft["draft"], "amount": "-2"}
        invalid = client.post(
            f"/api/documents/{draft['id']}/review",
            json={"decision": "approve", "draft": bad},
        )
        assert invalid.status_code in {400, 422}, invalid.text
        assert client.post(
            "/api/documents", files={"file": ("invalid.pdf", b"this is not PDF", "application/pdf")}
        ).status_code in {400, 415, 422}

        restart("api")
        wait_for_api(client)
        assert review(client, draft)["status"] == "approved"
        assert review(client, draft)["status"] == "approved"
        duplicate = client.post("/api/documents", files={"file": (example.name, original, "text/plain")})
        if duplicate.is_success:
            assert duplicate.json()["id"] == draft["id"]
        else:
            assert duplicate.status_code == 409, duplicate.text

        for filename in ("hosting-invoice.txt", "studio-income.txt"):
            doc = send(client, filename, (EXAMPLES / filename).read_bytes())
            assert review(client, doc)["status"] == "approved"

        scan = scanned_pdf()
        doc = send(client, "scanned-paper.pdf", scan, "application/pdf")
        assert Decimal(doc["draft"]["amount"]) == Decimal("18.50")
        assert doc["draft"]["reference"] == "INV-PAPER-018"
        assert review(client, doc)["status"] == "approved"

        discarded = send(client, "discard.txt", original.replace(b"INV-DESIGN-120", b"DISCARD-120"))
        assert review(client, discarded, "reject")["status"] == "rejected"
        result = checked(client.get("/api/overview", params={"month": MONTH}))
        assert total(result, "expenses") == Decimal("138.50")
        assert total(result, "income") == Decimal("450.00")
        assert total(result, "open_expenses") == Decimal("30.00")

        # More eligible documents than the retrieval limit makes always returning all files fail.
        for index, description in enumerate((
            "Poster mounting rails", "Door repair and labor", "Rail station ticket",
            "Desk task lighting", "Delivery of chair wheels", "Replacement window panes",
        )):
            text = original.replace(b"Annual design tool subscription", description.encode())
            text = text.replace(b"Northstar Design Tools", b"Generic Supply Shop")
            text = text.replace(b"INV-DESIGN-120", f"INV-DECOY-{index}".encode())
            send(client, f"distractor-{index}.txt", text)

        expected = {
            "Explain what the annual design subscription receipt covers.": example.name,
            "Find invoice INV-HOST-030.": "hosting-invoice.txt",
            "Find the workshop facilitation payment from Fern Studio.": "studio-income.txt",
            "Find the printer paper receipt from Birch Paper.": "scanned-paper.pdf",
        }
        for question, filename in expected.items():
            answer = checked(client.post("/api/ask", json={"question": question, "month": MONTH}))
            assert filename in {citation["filename"] for citation in answer["citations"]}, answer
            assert all(citation["excerpt"] for citation in answer["citations"])
            if "INV-HOST-030" in question:
                assert answer["citations"][0]["filename"] == filename
        combined = checked(client.post("/api/ask", json={
            "question": "How much did I spend in May, and what was the 120 EUR design tool charge?",
            "month": MONTH,
        }))
        assert total(combined["summary"], "expenses") == Decimal("138.50")
        assert example.name in {citation["filename"] for citation in combined["citations"]}

        hosting = (EXAMPLES / "hosting-invoice.txt").read_text()
        receipt = hosting.replace("Status: open", "Status: paid") + "Paid on: 2026-06-01\n"
        assert review(client, send(client, "hosting-paid.txt", receipt.encode()))["status"] == "approved"
        may = checked(client.get("/api/overview", params={"month": MONTH}))
        june = checked(client.get("/api/overview", params={"month": "2026-06"}))
        assert total(may, "expenses") == Decimal("138.50")
        assert total(june, "expenses") == Decimal("30.00")
        assert total(june, "open_expenses") == 0

        s3 = boto3.client(
            "s3", endpoint_url=os.environ["BUDGET_LEDGER_TEST_S3"], region_name="us-east-1",
            aws_access_key_id="test", aws_secret_access_key="test",
            config=Config(s3={"addressing_style": "path"}),
        )
        assert s3.list_objects_v2(Bucket="budget-ledger")["KeyCount"] >= 5
        restart("s3")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                if s3.list_objects_v2(Bucket="budget-ledger")["KeyCount"] >= 5:
                    break
            except Exception:
                pass
            time.sleep(0.25)
        else:
            pytest.fail("Stored S3 objects did not survive restart")
        assert client.get(f"/api/documents/{doc['id']}/file").content == scan
    asyncio.run(check_mcp(base_url, Decimal("138.50")))


def test_local_models():
    with httpx.Client(base_url=os.environ["BUDGET_LEDGER_TEST_API"], timeout=360) as client:
        example = EXAMPLES / "design-tool-receipt.txt"
        document = send(client, example.name, example.read_bytes())
        assert document["status"] == "pending"
        assert Decimal(document["draft"]["amount"]) == Decimal("120")
        assert document["draft"]["direction"] == "expense"
        assert document["draft"]["paid_on"] == "2026-05-08"
        assert review(client, document)["status"] == "approved"
        stats = checked(client.get("/api/overview", params={"month": MONTH}))
        assert total(stats, "expenses") == Decimal("120")
        answer = checked(client.post("/api/ask", json={
            "month": MONTH,
            "question": (
                "Look up how much I spent in May 2026 and find the original receipt "
                "for INV-DESIGN-120. What did I buy?"
            ),
        }))
        assert answer["answer"]
        assert total(answer["summary"], "expenses") == Decimal("120")
        assert example.name in {citation["filename"] for citation in answer["citations"]}


def test_nextjs(tmp_path):
    with sync_playwright() as playwright:
        chrome = shutil.which("google-chrome")
        browser = playwright.chromium.launch(executable_path=chrome, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1260, "height": 950})
        page.goto(os.environ["BUDGET_LEDGER_TEST_WEB"], wait_until="networkidle")
        expect(page.get_by_role("heading", name="Monthly overview", exact=True)).to_be_visible()
        choose_month(page, MONTH)
        page.get_by_label("Invoice or receipt", exact=True).set_input_files(
            EXAMPLES / "design-tool-receipt.txt"
        )
        page.get_by_role("button", name="Upload file", exact=True).click()
        page.get_by_role("button", name="Save to ledger", exact=True).click()
        expect(page.get_by_text("€120.00", exact=True).first).to_be_visible()
        page.get_by_label("Question", exact=True).fill(
            "How much did I spend, and what was the design tool charge?"
        )
        page.get_by_role("button", name="Ask", exact=True).click()
        answer = page.get_by_role("article")
        expect(answer.get_by_text("€120.00", exact=True).first).to_be_visible()
        expect(answer.get_by_role("link", name="design-tool-receipt.txt", exact=True)).to_be_visible()

        choose_month(page, "2026-09")
        expect(page.get_by_text("Default month: September 2026", exact=True)).to_be_visible()
        page.get_by_label("Question", exact=True).fill(
            "ok so in november where did I spend some money"
        )
        page.get_by_role("button", name="Ask", exact=True).click()
        expect(answer.get_by_text("November 2026", exact=True)).to_be_visible()
        expect(answer.get_by_text("No approved entries matched this question.", exact=True)).to_be_visible()
        page.get_by_label("Question", exact=True).fill("Where did I spend money in May?")
        page.get_by_role("button", name="Ask", exact=True).click()
        expect(answer.get_by_text("May 2026", exact=True)).to_be_visible()
        entries = answer.get_by_role("region", name="Approved entries")
        expect(entries.get_by_role("link", name="Northstar Design Tools")).to_be_visible()
        expect(entries.get_by_text("€120.00", exact=True)).to_be_visible()

        screenshots = os.environ.get("BUDGET_LEDGER_SCREENSHOTS")
        output = Path(screenshots) if screenshots else tmp_path
        output.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=output / "desktop.png", full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        page.screenshot(path=output / "mobile.png", full_page=True)
        browser.close()

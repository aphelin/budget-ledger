"""Render the eval documents and write their gold labels and the gold question answers.

Run from backend/ so its dependencies are available:

    cd backend && uv run --frozen python ../evals/generate.py

Output is deterministic for a given Pillow, reportlab and python-docx version: PDFs use
reportlab's invariant mode, images use Pillow's bundled font and a noise generator seeded by
the file name, and DOCX archives get fixed timestamps.
"""

import io
import json
import random
import re
import shutil
import sys
import textwrap
import zlib
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from docx import Document as WordDocument
from docx.shared import Pt
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from corpus import DOCUMENTS
from questions import DEFAULT_MONTH, QUESTIONS

EVALS = Path(__file__).resolve().parent
ROOT = EVALS.parent
DATA = EVALS / "data"
BASE_CURRENCY = "USD"
LEDGER_MONTHS = ("2026-07", "2026-08", "2026-09", "2026-10", "2026-11")
FIXED_TIME = datetime(2026, 1, 1)
# Runs of text separated by two or more spaces: the columns of a receipt line.
COLUMN_RE = re.compile(r"\S+(?: \S+)*")
LABEL_FIELDS = (
    "direction", "status", "counterparty", "reference", "description", "category",
    "amount", "currency", "issued_on", "paid_on", "recurring",
)


def document_format(name: str) -> str:
    """Return txt, pdf, scan (a PDF with no text layer), png or docx."""
    return "scan" if name.startswith("scan-") else Path(name).suffix.lstrip(".")


def render_pdf(doc: dict) -> bytes:
    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=A4, invariant=1)
    canvas.setTitle(Path(doc["name"]).stem)
    title, *lines = doc["text"].splitlines()
    y = A4[1] - 64
    canvas.setFont("Helvetica-Bold", 15)
    canvas.drawString(56, y, title)
    y -= 28
    # Courier keeps the receipt columns aligned the way the text was written.
    canvas.setFont("Courier", 9.5)
    for line in lines:
        canvas.drawString(56, y, line)
        y -= 14
    if hidden := doc.get("hidden"):
        canvas.setFillColorRGB(1, 1, 1)
        canvas.setFont("Helvetica", 6)
        for offset, part in enumerate(textwrap.wrap(hidden, 120)):
            canvas.drawString(56, 60 - offset * 8, part)
    canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def _paper(doc: dict) -> Image.Image:
    """Draw the text in black on a white grayscale page, keeping its columns."""
    font = ImageFont.load_default(size=30)
    lines = [
        [(match.start(), match.group()) for match in COLUMN_RE.finditer(line)]
        for line in doc["text"].rstrip("\n").splitlines()
    ]
    # The bundled font is proportional, so each column starts at its character offset times
    # the smallest advance that keeps it clear of the column before it.
    advance = max(
        [font.getlength("0")]
        + [
            (font.getlength(text) + 16) / (next_start - start)
            for segments in lines
            for (start, text), (next_start, _) in zip(segments, segments[1:])
        ]
    )
    margin, line_height = 60, 42
    right_edge = max(
        start * advance + font.getlength(text) for segments in lines for start, text in segments
    )
    width = margin * 2 + int(right_edge)
    image = Image.new("L", (width, margin * 2 + line_height * len(lines)), 255)
    draw = ImageDraw.Draw(image)
    for number, segments in enumerate(lines):
        for start, text in segments:
            draw.text(
                (margin + start * advance, margin + number * line_height), text, fill=25, font=font
            )
    return image


def _wear(image: Image.Image, rng: random.Random) -> Image.Image:
    """Add the mild skew, specks and softness of a phone photo or a cheap scan."""
    image = image.rotate(
        rng.uniform(-1.5, 1.5), resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255
    )
    pixels = image.load()
    for _ in range(image.width * image.height // 600):
        x, y = rng.randrange(image.width), rng.randrange(image.height)
        pixels[x, y] = rng.randrange(60, 190)
    return image.filter(ImageFilter.GaussianBlur(0.6))


def render_scan(doc: dict) -> bytes:
    image = _wear(_paper(doc), random.Random(zlib.crc32(doc["name"].encode())))
    buffer = io.BytesIO()
    # 200 dpi, a common office scanner setting.
    size = (image.width * 72 / 200, image.height * 72 / 200)
    canvas = Canvas(buffer, pagesize=size, invariant=1)
    canvas.drawImage(ImageReader(image), 0, 0, width=size[0], height=size[1])
    canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def render_png(doc: dict) -> bytes:
    image = _wear(_paper(doc), random.Random(zlib.crc32(doc["name"].encode())))
    photo = ImageOps.colorize(image, black=(34, 32, 40), white=(244, 240, 229))
    buffer = io.BytesIO()
    photo.save(buffer, format="PNG")
    return buffer.getvalue()


def _stable_zip(data: bytes) -> bytes:
    """Rewrite a zip archive with fixed timestamps so equal content gives equal bytes."""
    buffer = io.BytesIO()
    with ZipFile(io.BytesIO(data)) as source, ZipFile(buffer, "w", ZIP_DEFLATED) as target:
        for info in source.infolist():
            fixed = ZipInfo(info.filename, date_time=FIXED_TIME.timetuple()[:6])
            fixed.compress_type = ZIP_DEFLATED
            fixed.external_attr = 0o644 << 16
            target.writestr(fixed, source.read(info))
    return buffer.getvalue()


def render_docx(doc: dict) -> bytes:
    document = WordDocument()
    properties = document.core_properties
    properties.author = properties.last_modified_by = "Budget Ledger evals"
    properties.created = properties.modified = FIXED_TIME
    properties.revision = 1
    title, *lines = doc["text"].splitlines()
    document.add_heading(title, level=1)
    for line in lines:
        if line != "{table}":
            document.add_paragraph(line)
            continue
        header, *rows = doc["table"]
        table = document.add_table(rows=1 + len(rows), cols=len(header))
        table.style = "Table Grid"
        for row, values in zip(table.rows, [header, *rows]):
            for cell, value in zip(row.cells, values):
                cell.text = value
        for cell in table.rows[0].cells:
            for run in cell.paragraphs[0].runs:
                run.bold = True
    if footer := doc.get("footer"):
        paragraph = document.sections[0].footer.paragraphs[0]
        paragraph.text = footer
        for run in paragraph.runs:
            run.font.size = Pt(7)
    buffer = io.BytesIO()
    document.save(buffer)
    return _stable_zip(buffer.getvalue())


RENDERERS = {
    "txt": lambda doc: doc["text"].encode("utf-8"),
    "pdf": render_pdf,
    "scan": render_scan,
    "png": render_png,
    "docx": render_docx,
}


def check_corpus() -> None:
    names = [doc["name"] for doc in DOCUMENTS]
    stems = {Path(name).stem for name in names}
    assert len(stems) == len(names), "document names must be unique without the extension"
    for doc in DOCUMENTS:
        assert tuple(doc["label"]) == LABEL_FIELDS, doc["name"]
        fmt = document_format(doc["name"])
        assert fmt in RENDERERS, doc["name"]
        if fmt in ("scan", "png"):
            # The bundled font has no glyphs beyond ASCII; anything else renders as boxes.
            assert doc["text"].isascii(), f"{doc['name']}: image text must be ASCII"
        if fmt == "pdf":
            doc["text"].encode("cp1252")
        assert ("table" in doc) == ("{table}" in doc["text"]), doc["name"]


def write_documents() -> None:
    for folder in (DATA / "documents", DATA / "labels"):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
    for doc in DOCUMENTS:
        fmt = document_format(doc["name"])
        (DATA / "documents" / doc["name"]).write_bytes(RENDERERS[fmt](doc))
        label = {
            "document": doc["name"],
            "format": fmt,
            "kind": doc["kind"],
            **doc["label"],
            "accept": doc.get("accept", {}),
            "injection": doc.get("injection"),
        }
        path = DATA / "labels" / f"{Path(doc['name']).stem}.json"
        path.write_text(json.dumps(label, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


@dataclass(frozen=True)
class Entry:
    name: str
    direction: str
    status: str
    counterparty: str
    category: str
    currency: str
    amount: Decimal
    base: Decimal
    issued_on: date
    paid_on: date | None


def ledger_entries() -> list[Entry]:
    # The ledger's own FX table and rounding, so gold totals match what its SQL reports.
    sys.path.insert(0, str(ROOT / "backend"))
    from ledger.fx import convert_amount

    entries = []
    for doc in DOCUMENTS:
        label = doc["label"]
        amount = Decimal(label["amount"])
        entries.append(
            Entry(
                name=doc["name"],
                direction=label["direction"],
                status=label["status"],
                counterparty=label["counterparty"],
                category=label["category"],
                currency=label["currency"],
                amount=amount,
                base=convert_amount(amount, label["currency"], BASE_CURRENCY),
                issued_on=date.fromisoformat(label["issued_on"]),
                paid_on=date.fromisoformat(label["paid_on"]) if label["paid_on"] else None,
            )
        )
    return entries


def _span(total: dict) -> tuple[date, date] | None:
    if month := total.get("month"):
        start = date.fromisoformat(f"{month}-01")
        return start, start.replace(day=monthrange(start.year, start.month)[1])
    if "start" in total:
        return date.fromisoformat(total["start"]), date.fromisoformat(total["end"])
    return None


def _counted(entry: Entry, metric: str, span: tuple[date, date] | None) -> bool:
    """Apply the ledger summary's rules: cash moved in the period, or still open at its end."""
    if entry.direction != ("income" if metric.endswith("income") else "expense"):
        return False
    outstanding = metric.startswith("open_")
    if span is None:
        return entry.status == ("open" if outstanding else "paid")
    start, end = span
    if outstanding:
        return entry.issued_on <= end and (entry.paid_on is None or entry.paid_on > end)
    return entry.paid_on is not None and start <= entry.paid_on <= end


def _matches(entry: Entry, total: dict) -> bool:
    if "category" in total and entry.category != total["category"]:
        return False
    if "categories" in total and entry.category not in total["categories"]:
        return False
    return "vendor" not in total or total["vendor"].casefold() in entry.counterparty.casefold()


def _hits(entries: list[Entry], total: dict, metric: str) -> list[Entry]:
    span = _span(total)
    return [e for e in entries if _matches(e, total) and _counted(e, metric, span)]


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))


def _base_sum(entries: list[Entry]) -> Decimal:
    return sum((e.base for e in entries), Decimal(0))


def gold_total(entries: list[Entry], total: dict) -> tuple[str, list[str]]:
    """Return the base-currency total and every amount that states it exactly."""
    metric = total["metric"]
    if metric == "net":
        net = _base_sum(_hits(entries, total, "income")) - _base_sum(
            _hits(entries, total, "expenses")
        )
        return _money(net), [_money(net)]
    hits = _hits(entries, total, "expenses" if metric == "largest_expense" else metric)
    assert hits, f"no gold entries match {total}"
    if metric == "largest_expense":
        hits = [max(hits, key=lambda e: e.base)]
    base = _money(_base_sum(hits))
    answers = [base]
    currencies = {e.currency for e in hits}
    if currencies != {BASE_CURRENCY} and len(currencies) == 1:
        answers.append(str(sum((e.amount for e in hits), Decimal(0))))
    return base, answers


def ledger_checks(entries: list[Entry]) -> list[dict]:
    metrics = ("income", "expenses", "open_income", "open_expenses")
    return [
        {
            "month": month,
            **{
                metric: _money(_base_sum(_hits(entries, {"month": month}, metric)))
                for metric in metrics
            },
        }
        for month in LEDGER_MONTHS
    ]


def known_amounts(entries: list[Entry], checks: list[dict]) -> list[str]:
    """Amounts an answer about something absent from the ledger has no reason to state."""
    values = {e.amount for e in entries} | {e.base for e in entries}
    values |= {Decimal(check[key]) for check in checks for key in check if key != "month"}
    # Small whole numbers also read as counts and days, so they prove nothing.
    return sorted(
        {_money(v) for v in values if v > 0 and (v != v.to_integral_value() or v >= 100)},
        key=Decimal,
    )


def build_questions(entries: list[Entry]) -> dict:
    by_name = {e.name: e for e in entries}
    questions = []
    for spec in QUESTIONS:
        question = {"month": DEFAULT_MONTH, **spec}
        if total := spec.get("total"):
            question["gold_total"], answers = gold_total(entries, total)
            question["amounts"] = [answers]
        if name := question.pop("amount_of", None):
            entry = by_name[name]
            question["amounts"] = [list(dict.fromkeys([str(entry.amount), _money(entry.base)]))]
        for name in question.get("cite", []):
            assert name in by_name, f"{spec['id']} cites unknown document {name}"
        questions.append(question)
    checks = ledger_checks(entries)
    return {
        "base_currency": BASE_CURRENCY,
        "default_month": DEFAULT_MONTH,
        "ledger_checks": checks,
        "known_amounts": known_amounts(entries, checks),
        "questions": questions,
    }


def main() -> None:
    check_corpus()
    write_documents()
    gold = build_questions(ledger_entries())
    (DATA / "questions.json").write_text(
        json.dumps(gold, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Wrote {len(DOCUMENTS)} documents and {len(gold['questions'])} questions to {DATA}")


if __name__ == "__main__":
    main()

import io
import shutil

import pytest
from docx import Document as WordDocument
from PIL import Image
from pypdf import PdfWriter
from reportlab.pdfgen.canvas import Canvas

from ledger import documents
from ledger.schemas import SourcePage


def test_utf8_body_and_filename():
    name = documents.clean_filename(r"C:\fakepath\Reçu.txt")
    media_type, pages = documents.read_document(name, "€12.00\nShop".encode())
    assert media_type == "text/plain; charset=utf-8"
    assert pages == [SourcePage(label="Text", text="€12.00\nShop")]


@pytest.mark.parametrize(
    ("filename", "body", "status"),
    [
        ("file.txt", b"", 422),
        ("file.txt", b"\xff", 422),
        ("file.txt", b"plain\x00binary", 422),
        ("file.txt", b" " * (documents.MAX_FILE_BYTES + 1), 413),
        ("file.exe", b"42", 415),
        ("file.pdf", b"not a pdf", 422),
        ("file.docx", b"not a word document", 422),
        ("file.png", b"not an image", 422),
    ],
)
def test_invalid_file_rejected(filename, body, status):
    with pytest.raises(documents.DocumentError) as exc:
        documents.read_document(filename, body)
    assert exc.value.status_code == status


def test_text_pdf_preserves_page_numbers():
    data = io.BytesIO()
    pdf = Canvas(data)
    for text in ["Invoice Ref-224", "Balance due 123.45"]:
        pdf.drawString(80, 700, text)
        pdf.showPage()
    pdf.save()

    _, pages = documents.read_document("invoice.pdf", data.getvalue())
    assert [page.label for page in pages] == ["Page 1", "Page 2"]
    assert pages[1].text == "Balance due 123.45"


def test_password_protected_pdf_rejected():
    data = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=10, height=10)
    writer.encrypt("example-password")
    writer.write(data)
    with pytest.raises(documents.DocumentError, match="Unlock"):
        documents.read_document("receipt.pdf", data.getvalue())


def test_word_preserves_document_order_and_table_sources():
    data = io.BytesIO()
    docx = WordDocument()
    docx.add_paragraph("Invoice Ref-224")
    table = docx.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Amount"
    table.cell(0, 1).text = "123.45"
    docx.add_paragraph("Invoice issued in May")
    docx.save(data)

    _, pages = documents.read_document("invoice.docx", data.getvalue())
    assert [page.label for page in pages] == ["Paragraph 1", "Table 1", "Paragraph 2"]
    assert pages[1].text == "Amount | 123.45"


def test_uploaded_photo_runs_ocr_with_time_budget(monkeypatch):
    data = io.BytesIO()
    Image.new("RGB", (300, 150)).save(data, format="JPEG")

    def ocr(image, *, timeout):
        assert image.mode == "L" and image.size == (300, 150)
        assert 0 < timeout <= 15
        return "Total 123.45\n"

    monkeypatch.setattr(documents.pytesseract, "image_to_string", ocr)
    _, pages = documents.read_document("invoice.jpeg", data.getvalue())
    assert pages == [SourcePage(label="Image", text="Total 123.45")]


@pytest.mark.skipif(not shutil.which("pdftoppm"), reason="Requires Poppler")
def test_scanned_pdf_renders_bitmap_before_ocr(monkeypatch):
    data = io.BytesIO()
    Image.new("RGB", (300, 150)).save(data, format="PDF")

    def ocr(image, *, timeout):
        assert image.mode == "L" and max(image.size) == 2200
        assert 0 < timeout <= 15
        return "Total 123.45"

    monkeypatch.setattr(documents.pytesseract, "image_to_string", ocr)
    _, pages = documents.read_document("invoice.pdf", data.getvalue())
    assert pages == [SourcePage(label="Page 1", text="Total 123.45")]


def test_evidence_comparison_normalizes_whitespace_and_case():
    page = SourcePage(label="Page 2", text="Paid\n    EUR 123.45")
    assert documents.contains_excerpt(page, "paid EUR 123.45")
    assert not documents.contains_excerpt(page, "EUR 123.54")


def test_transparent_rgba_png_composites_onto_white_before_ocr(monkeypatch):
    data = io.BytesIO()
    rgba = Image.new("RGBA", (120, 60), (0, 0, 0, 0))
    rgba.putpixel((10, 10), (0, 0, 0, 255))
    rgba.save(data, format="PNG")

    def ocr(image, *, timeout):
        assert image.mode == "L"
        assert image.getpixel((0, 0)) == 255
        assert image.getpixel((10, 10)) == 0
        return "Transparent PNG text"

    monkeypatch.setattr(documents.pytesseract, "image_to_string", ocr)
    _, pages = documents.read_document("scan.png", data.getvalue())
    assert pages == [SourcePage(label="Image", text="Transparent PNG text")]


def test_word_extracts_header_and_footer_when_present():
    data = io.BytesIO()
    docx = WordDocument()
    docx.sections[0].header.paragraphs[0].text = "Invoice INV-HDR-99"
    docx.add_paragraph("Body line")
    docx.sections[0].footer.paragraphs[0].text = "Bank IBAN DE00"
    docx.save(data)

    _, pages = documents.read_document("header.docx", data.getvalue())
    assert pages == [
        SourcePage(label="Paragraph 1", text="Body line"),
        SourcePage(label="Header 1", text="Invoice INV-HDR-99"),
        SourcePage(label="Footer 1", text="Bank IBAN DE00"),
    ]


def test_word_extracts_merged_table_cells_and_header_footer_tables():
    data = io.BytesIO()
    docx = WordDocument()
    section = docx.sections[0]
    hdr_table = section.header.add_table(rows=1, cols=2, width=4_000_000)
    hdr_table.cell(0, 0).text = "Studio North"
    hdr_table.cell(0, 1).text = "INV-RET-2026-05"

    docx.add_paragraph("Monthly Retainer Invoice")
    table = docx.add_table(rows=3, cols=3)
    table.cell(0, 0).text = "Item"
    table.cell(0, 1).text = "Qty"
    table.cell(0, 2).text = "Amount"
    table.cell(1, 0).text = "Design retainer\nMay 2026"
    table.cell(1, 1).text = "1"
    table.cell(1, 2).text = "2,400.00 EUR"
    merged = table.cell(2, 0).merge(table.cell(2, 1))
    merged.text = "Grand Total"
    table.cell(2, 2).text = "2,400.00 EUR"

    ftr_table = section.footer.add_table(rows=1, cols=2, width=4_000_000)
    ftr_table.cell(0, 0).text = "Status: Paid"
    ftr_table.cell(0, 1).text = "2026-05-20"
    docx.save(data)

    _, pages = documents.read_document("retainer.docx", data.getvalue())
    by_label = {page.label: page.text for page in pages}
    assert by_label["Paragraph 1"] == "Monthly Retainer Invoice"
    assert by_label["Table 1"] == (
        "Item | Qty | Amount\n"
        "Design retainer May 2026 | 1 | 2,400.00 EUR\n"
        "Grand Total | 2,400.00 EUR"
    )
    assert "Studio North | INV-RET-2026-05" in by_label["Header 1"]
    assert "Status: Paid | 2026-05-20" in by_label["Footer 1"]


def test_jpeg_exif_orientation_transposed_before_ocr(monkeypatch):
    data = io.BytesIO()
    img = Image.new("RGB", (300, 150), "white")
    exif = img.getexif()
    exif[274] = 6  # Orientation: Rotate 90 CW -> width/height swap to (150, 300)
    img.save(data, format="JPEG", exif=exif)

    def ocr(image, *, timeout):
        assert image.mode == "L"
        assert image.size == (150, 300)
        return "Bistro Dinner 52.30 EUR"

    monkeypatch.setattr(documents.pytesseract, "image_to_string", ocr)
    _, pages = documents.read_document("bistro.jpg", data.getvalue())
    assert pages == [SourcePage(label="Image", text="Bistro Dinner 52.30 EUR")]


@pytest.mark.parametrize(
    ("filename", "body"),
    [
        ("truncated.pdf", b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\n"),
        ("garbage.pdf", b"%PDF-1.7\n\x00\xff\xfe\xfd"),
        (
            "truncated.png",
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00",
        ),
        (
            "truncated.jpg",
            b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xda",
        ),
    ],
)
def test_malformed_pdf_and_images_raise_422_document_error(filename, body):
    with pytest.raises(documents.DocumentError) as exc:
        documents.read_document(filename, body)
    assert exc.value.status_code == 422


@pytest.mark.parametrize(
    "exc_cls",
    [ValueError, NotImplementedError, OSError, SyntaxError],
)
def test_pdf_and_image_parser_errors_become_422_document_error(monkeypatch, exc_cls):
    def boom(*_args, **_kwargs):
        raise exc_cls("corrupt stream")

    monkeypatch.setattr(documents, "PdfReader", boom)
    with pytest.raises(documents.DocumentError, match="PDF could not be read") as pdf_exc:
        documents.read_document("bad.pdf", b"%PDF-1.4\n")
    assert pdf_exc.value.status_code == 422

    img_buf = io.BytesIO()
    Image.new("RGB", (32, 32), "white").save(img_buf, format="PNG")
    monkeypatch.setattr(documents.ImageOps, "exif_transpose", boom)
    with pytest.raises(documents.DocumentError, match="image could not be read") as img_exc:
        documents.read_document("bad.png", img_buf.getvalue())
    assert img_exc.value.status_code == 422


def test_unreadable_pdf_resources_are_logged_and_read_as_text_only(caplog):
    class BrokenPage:
        def get(self, _key):
            raise KeyError("/Resources")

    with caplog.at_level("WARNING", logger="ledger.documents"):
        assert documents._page_has_image_xobject(BrokenPage()) is False
    assert "Could not inspect PDF page images" in caplog.text

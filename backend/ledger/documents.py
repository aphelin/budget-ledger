"""Read supported formats while preserving source locations."""

import io
import logging
import re
import struct
import subprocess
import time
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

import pytesseract
from docx import Document as WordDocument
from docx.opc.exceptions import PackageNotFoundError
from docx.table import Table
from lxml.etree import XMLSyntaxError
from PIL import Image, ImageOps
from pypdf import PdfReader
from pypdf.errors import DependencyError, PyPdfError

from ledger.schemas import SourcePage

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_TEXT_CHARS = 24_000
MAX_PDF_PAGES = 20
MAX_OCR_PAGES = 8
MAX_PIXELS = 16_000_000
OCR_SECONDS = 45
MAX_DOCX_ENTRIES = 1_000
MAX_DOCX_EXPANDED_BYTES = 32 * 1024 * 1024
MAX_DOCX_TABLE_DEPTH = 8
_ZIP_CHUNK_BYTES = 65_536

_INVISIBLE_CONTROL_RE = re.compile(
    r"[\x00\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]"
)

MEDIA_TYPES = {
    ".txt": "text/plain; charset=utf-8",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


class DocumentError(ValueError):
    """The upload cannot be turned into a safe, supported source."""

    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def _strip_invisible_controls(text: str) -> str:
    return _INVISIBLE_CONTROL_RE.sub("", text)


def clean_filename(filename: str | None) -> str:
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if (
        not name
        or len(name) > 180
        or not name.isprintable()
        or _INVISIBLE_CONTROL_RE.search(name)
    ):
        raise DocumentError("Choose a file with a valid filename.")
    return name


def read_document(filename: str, data: bytes) -> tuple[str, list[SourcePage]]:
    if not data:
        raise DocumentError("The selected file is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise DocumentError("The maximum upload size is 8 MiB.", 413)
    suffix = Path(filename).suffix.lower()
    if suffix not in MEDIA_TYPES:
        raise DocumentError("Upload a PDF, DOCX, TXT, JPEG, or PNG file.", 415)

    deadline = time.monotonic() + OCR_SECONDS
    if suffix == ".txt":
        pages = _read_text(data)
    elif suffix == ".docx":
        pages = _read_word(data)
    elif suffix == ".pdf":
        pages = _read_pdf(data, deadline)
    else:
        image_format = "PNG" if suffix == ".png" else "JPEG"
        pages = [
            SourcePage(label="Image", text=_ocr_image(io.BytesIO(data), deadline, image_format))
        ]

    pages = [
        SourcePage(label=page.label, text=cleaned)
        for page in pages
        if (cleaned := _strip_invisible_controls(page.text).strip())
    ]
    if not pages:
        raise DocumentError("No readable text was found in this document.")
    if sum(len(page.label) + len(page.text) + 4 for page in pages) > MAX_TEXT_CHARS:
        raise DocumentError("The document has too much text. Upload a shorter excerpt.")
    return MEDIA_TYPES[suffix], pages


def _read_text(data: bytes) -> list[SourcePage]:
    try:
        contents = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DocumentError("Save the text file as UTF-8 and try again.") from exc
    if any(ord(char) < 32 and char not in "\t\r\n\f" for char in contents):
        raise DocumentError("This file does not contain plain text.")
    return [SourcePage(label="Text", text=contents)]


def _extract_table_text(table: Table, *, _depth: int = 0) -> str:
    if _depth > MAX_DOCX_TABLE_DEPTH:
        return ""
    rows: list[str] = []
    for row in table.rows:
        cells: list[str] = []
        seen_tcs: set[int] = set()
        for cell in row.cells:
            tc_id = id(cell._tc)
            if tc_id in seen_tcs:
                continue
            seen_tcs.add(tc_id)
            cell_parts = [
                cleaned for p in cell.paragraphs if (cleaned := " ".join(p.text.split()))
            ]
            for nested in cell.tables:
                nested_text = _extract_table_text(nested, _depth=_depth + 1)
                if nested_text:
                    cell_parts.append(nested_text)
            cell_text = " ".join(cell_parts).strip()
            if cell_text:
                cells.append(cell_text)
        if cells:
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def _extract_header_footer_text(part) -> str:
    lines: list[str] = []
    for block in part.iter_inner_content():
        if isinstance(block, Table):
            table_text = _extract_table_text(block)
            if table_text:
                lines.append(table_text)
        else:
            text = block.text.strip()
            if text:
                lines.append(text)
    return "\n".join(lines)


def _read_word(data: bytes) -> list[SourcePage]:
    try:
        _check_docx_expanded_size(data)
        document = WordDocument(io.BytesIO(data))
        pages = _word_body_pages(document)
        seen = {page.text.strip() for page in pages}
        return pages + _word_header_footer_pages(document, seen=seen)
    except DocumentError:
        raise
    except (
        BadZipFile,
        KeyError,
        PackageNotFoundError,
        XMLSyntaxError,
        RuntimeError,
        ValueError,
        TypeError,
        AttributeError,
        IndexError,
        EOFError,
        OSError,
        zlib.error,
    ) as exc:
        raise DocumentError("Choose a valid, unencrypted DOCX document.") from exc


def _check_docx_expanded_size(data: bytes) -> None:
    """Refuse a DOCX whose members expand past the limit, counting the bytes actually read."""
    with ZipFile(io.BytesIO(data)) as archive:
        files = archive.infolist()
        if len(files) > MAX_DOCX_ENTRIES:
            raise DocumentError("The expanded Word document is too large.")
        if "word/document.xml" not in archive.namelist():
            raise DocumentError("Choose a valid DOCX document.")
        total_bytes = 0
        for info in files:
            if info.file_size > MAX_DOCX_EXPANDED_BYTES:
                raise DocumentError("The expanded Word document is too large.")
            with archive.open(info, "r") as member:
                while chunk := member.read(_ZIP_CHUNK_BYTES):
                    total_bytes += len(chunk)
                    if total_bytes > MAX_DOCX_EXPANDED_BYTES:
                        raise DocumentError("The expanded Word document is too large.")


def _word_body_pages(document) -> list[SourcePage]:
    pages = []
    paragraph_number = table_number = 0
    for block in document.iter_inner_content():
        if isinstance(block, Table):
            table_number += 1
            pages.append(SourcePage(label=f"Table {table_number}", text=_extract_table_text(block)))
        else:
            paragraph_number += 1
            pages.append(SourcePage(label=f"Paragraph {paragraph_number}", text=block.text))
    return pages


def _word_header_footer_pages(document, *, seen: set[str]) -> list[SourcePage]:
    """Headers and footers whose text the body and earlier sections do not already hold."""
    pages = []
    numbers = {"Header": 0, "Footer": 0}
    for index, section in enumerate(document.sections):
        parts = [("Header", section.header), ("Footer", section.footer)]
        if section.different_first_page_header_footer:
            parts = [
                ("Header", section.first_page_header),
                ("Footer", section.first_page_footer),
                *parts,
            ]
        for kind, part in parts:
            if index > 0 and part.is_linked_to_previous:
                continue
            combined = _extract_header_footer_text(part)
            if not combined or combined in seen:
                continue
            seen.add(combined)
            numbers[kind] += 1
            pages.append(SourcePage(label=f"{kind} {numbers[kind]}", text=combined))
    return pages


def _page_has_image_xobject(page, *, _depth: int = 0, _seen: set[int] | None = None) -> bool:
    """Check PDF /Resources /XObject metadata for /Image without decoding image streams."""
    if _depth > 4:
        return False
    seen = _seen if _seen is not None else set()
    try:
        resources = page.get("/Resources")
        if resources is None:
            return False
        if hasattr(resources, "get_object"):
            resources = resources.get_object()
        if not isinstance(resources, dict):
            return False
        xobjects = resources.get("/XObject")
        if xobjects is None:
            return False
        if hasattr(xobjects, "get_object"):
            xobjects = xobjects.get_object()
        if not isinstance(xobjects, dict):
            return False
        for value in xobjects.values():
            obj = value.get_object() if hasattr(value, "get_object") else value
            obj_id = id(obj)
            if obj_id in seen:
                continue
            seen.add(obj_id)
            if not isinstance(obj, dict):
                continue
            subtype = obj.get("/Subtype")
            if subtype == "/Image":
                return True
            if subtype == "/Form" and _page_has_image_xobject(
                obj, _depth=_depth + 1, _seen=seen
            ):
                return True
    except (PyPdfError, KeyError, TypeError, ValueError, AttributeError) as exc:
        # Malformed resources: the page is then read as text only, without OCR.
        logger.warning("Could not inspect PDF page images: %s", exc)
        return False
    return False


def _read_pdf(data: bytes, deadline: float) -> list[SourcePage]:
    if not data.startswith(b"%PDF-"):
        raise DocumentError("Choose a valid PDF document.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise DocumentError("Unlock the PDF before uploading it.")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise DocumentError(f"Upload a PDF with at most {MAX_PDF_PAGES} pages.")
        pages = []
        scans = 0
        with TemporaryDirectory() as temporary:
            source = Path(temporary) / "document.pdf"
            for number, page in enumerate(reader.pages, 1):
                contents = page.extract_text() or ""
                has_short_text = sum(char.isalnum() for char in contents) < 24
                if has_short_text and (not contents.strip() or _page_has_image_xobject(page)):
                    scans += 1
                    if scans > MAX_OCR_PAGES:
                        raise DocumentError(
                            f"Upload a PDF with at most {MAX_OCR_PAGES} scanned pages."
                        )
                    if scans == 1:
                        source.write_bytes(data)
                    contents = _ocr_page(source, number, deadline) or contents
                pages.append(SourcePage(label=f"Page {number}", text=contents))
            return pages
    except DocumentError:
        raise
    except (
        PyPdfError,
        DependencyError,
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        IndexError,
        OverflowError,
        ZeroDivisionError,
        EOFError,
        NotImplementedError,
        OSError,
        SyntaxError,
        RecursionError,
        RuntimeError,
        zlib.error,
    ) as exc:
        raise DocumentError("This PDF could not be read.") from exc


def _time_left(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise DocumentError("This document took too long to scan. Try a smaller file.")
    return min(remaining, 15.0)


def _ocr_page(source: Path, number: int, deadline: float) -> str:
    output = source.with_name(f"scan-{number}")
    try:
        subprocess.run(
            [
                "pdftoppm",
                "-f",
                str(number),
                "-l",
                str(number),
                "-scale-to",
                "2200",
                "-png",
                "-singlefile",
                str(source),
                str(output),
            ],
            check=True,
            timeout=_time_left(deadline),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        raise DocumentError("Poppler is required to read scanned PDFs.", 503) from exc
    except subprocess.TimeoutExpired as exc:
        raise DocumentError("This PDF page took too long to render.") from exc
    except subprocess.CalledProcessError as exc:
        raise DocumentError(f"PDF page {number} could not be rendered.") from exc
    return _ocr_image(output.with_suffix(".png"), deadline, "PNG")


def _ocr_image(source: io.BytesIO | Path, deadline: float, image_format: str) -> str:
    try:
        with Image.open(source) as image:
            allowed_formats = {"JPEG", "MPO"} if image_format == "JPEG" else {image_format}
            if image.format not in allowed_formats:
                raise DocumentError(f"Choose a valid {image_format} image.")
            if image.width * image.height > MAX_PIXELS:
                raise DocumentError("Resize the image below 16 megapixels.")
            transposed = ImageOps.exif_transpose(image)
            if transposed.mode in ("RGBA", "LA") or (
                transposed.mode == "P" and "transparency" in transposed.info
            ):
                rgba = transposed.convert("RGBA")
                background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                grayscale = Image.alpha_composite(background, rgba).convert("L")
            else:
                grayscale = transposed.convert("L")
            return pytesseract.image_to_string(grayscale, timeout=_time_left(deadline)).strip()
    except DocumentError:
        raise
    except pytesseract.TesseractNotFoundError as exc:
        raise DocumentError("Tesseract is required to read scanned pages.", 503) from exc
    except (
        OSError,
        Image.DecompressionBombError,
        ValueError,
        TypeError,
        EOFError,
        struct.error,
        zlib.error,
        ZeroDivisionError,
        NotImplementedError,
        SyntaxError,
    ) as exc:
        raise DocumentError("This image could not be read.") from exc
    except RuntimeError as exc:
        raise DocumentError("OCR could not finish reading this image.") from exc


def contains_excerpt(page: SourcePage, excerpt: str) -> bool:
    needle = " ".join(_strip_invisible_controls(excerpt).split()).casefold()
    text = " ".join(_strip_invisible_controls(page.text).split()).casefold()
    return needle in text

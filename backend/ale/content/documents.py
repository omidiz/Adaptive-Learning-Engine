"""Turn an uploaded file into numbered pages of text.

A "page" is a PDF page, a slide, or a slice of a text or Word file. Page numbers
start at 1 everywhere, as they do in a PDF viewer.
"""

import io
import re
import threading
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum

import docx
import pptx
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from docx.table import Table

MAX_PAGES = 600
TEXT_PAGE_CHARS = 3_000
# Office files are zip archives; this stops one that unpacks to something huge.
MAX_UNPACKED_BYTES = 300 * 1024 * 1024
PAGE_IMAGE_WIDTH = 1_200

# PDFium must not be called from two threads at once.
_pdfium_lock = threading.Lock()


class DocumentKind(StrEnum):
    PDF = "pdf"
    TEXT = "text"
    WORD = "word"
    SLIDES = "slides"


class UnreadableDocument(Exception):
    """`code` is stable, for the UI to translate."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ReadDocument:
    kind: DocumentKind
    pages: list[str]


def read_document(data: bytes) -> ReadDocument:
    if data.startswith(b"%PDF-"):
        kind, pages = DocumentKind.PDF, _read_pdf(data)
    elif data.startswith(b"PK\x03\x04"):
        kind, pages = _read_office(data)
    else:
        kind, pages = DocumentKind.TEXT, _split_text(_decode(data))
    if len(pages) > MAX_PAGES:
        raise UnreadableDocument("too_many_pages")
    # PostgreSQL text cannot hold NUL, and UTF-8 cannot hold lone surrogates.
    pages = [p.replace("\x00", "").encode("utf-8", "ignore").decode().strip() for p in pages]
    # A PDF without text is a scan, which is fine; any other file without text is empty.
    if not pages or (kind is not DocumentKind.PDF and not any(pages)):
        raise UnreadableDocument("empty")
    return ReadDocument(kind, pages)


def render_pdf_page(data: bytes, number: int) -> bytes:
    """The page as a JPEG."""
    with _pdfium_lock, pdfium.PdfDocument(data) as pdf:
        page = pdf[number - 1]
        image = page.render(scale=PAGE_IMAGE_WIDTH / page.get_width()).to_pil()
    output = io.BytesIO()
    image.convert("RGB").save(output, "JPEG", quality=85)
    return output.getvalue()


def slice_pdf(data: bytes, first: int, last: int) -> bytes:
    """A new PDF with only pages `first` to `last`, inclusive."""
    output = io.BytesIO()
    with _pdfium_lock, pdfium.PdfDocument(data) as pdf, pdfium.PdfDocument.new() as part:
        part.import_pages(pdf, list(range(first - 1, last)))
        part.save(output)
    return output.getvalue()


# --- PDF ---------------------------------------------------------------------

# Letters and marks of the Arabic script, without its digits and punctuation.
_ARABIC = re.compile(
    "[\u0620-\u065f\u066e-\u06d3\u06d5-\u06ef\u06fa-\u06ff\ufb50-\ufdff\ufe70-\ufeff]"
)


def _read_pdf(data: bytes) -> list[str]:
    with _pdfium_lock:
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as error:
            locked = error.err_code == pdfium_c.FPDF_ERR_PASSWORD
            raise UnreadableDocument("password" if locked else "damaged") from None
        with pdf:
            if len(pdf) > MAX_PAGES:
                raise UnreadableDocument("too_many_pages")
            try:
                return [_pdf_page_text(page) for page in pdf]
            except pdfium.PdfiumError:
                raise UnreadableDocument("damaged") from None


def _pdf_page_text(page: pdfium.PdfPage) -> str:
    textpage = page.get_textpage()
    text = textpage.get_text_range()
    if _ARABIC.search(text):
        text = _right_to_left_text(textpage)
    # U+FFFE and U+0002 mark a word hyphenated across two lines.
    text = re.sub("[\ufffe\x02]\\s*", "", text)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _right_to_left_text(textpage: pdfium.PdfTextPage) -> str:
    """Page text with every Arabic-script word in reading order.

    PDFium returns some of these words backwards ("لصف" for "فصل"), depending on how
    the PDF was made. The position of the letters tells which: read in the right
    order, each one is to the left of the one before.
    """
    result: list[str] = []
    word: list[tuple[str, float]] = []

    def finish_word() -> None:
        if word and word[0][1] < word[-1][1]:
            word.reverse()
        result.extend(char for char, _ in word)
        word.clear()

    for index in range(textpage.count_chars()):
        char = chr(pdfium_c.FPDFText_GetUnicode(textpage, index))
        if _ARABIC.match(char):
            word.append((char, textpage.get_charbox(index)[0]))
        else:
            finish_word()
            result.append(char)
    finish_word()
    return "".join(result)


# --- Office ------------------------------------------------------------------


def _read_office(data: bytes) -> tuple[DocumentKind, list[str]]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
            if sum(info.file_size for info in archive.infolist()) > MAX_UNPACKED_BYTES:
                raise UnreadableDocument("too_large_unpacked")
        if "word/document.xml" in names:
            return DocumentKind.WORD, _split_text("\n\n".join(_word_blocks(data)))
        if "ppt/presentation.xml" in names:
            slides = pptx.Presentation(io.BytesIO(data)).slides
            return DocumentKind.SLIDES, ["\n".join(_slide_lines(slide)) for slide in slides]
    except UnreadableDocument:
        raise
    except Exception:
        # The Office libraries raise many unrelated types on malformed files.
        raise UnreadableDocument("damaged") from None
    raise UnreadableDocument("unsupported")


def _word_blocks(data: bytes) -> Iterator[str]:
    for block in docx.Document(io.BytesIO(data)).iter_inner_content():
        text = _table_text(block) if isinstance(block, Table) else block.text
        if text.strip():
            yield text


def _slide_lines(slide) -> Iterator[str]:
    yield from _shape_lines(slide.shapes)
    if slide.has_notes_slide and (notes := slide.notes_slide.notes_text_frame):
        yield notes.text


def _shape_lines(shapes) -> Iterator[str]:
    for shape in shapes:
        if hasattr(shape, "shapes"):  # a group
            yield from _shape_lines(shape.shapes)
        elif shape.has_text_frame:
            yield shape.text_frame.text
        elif getattr(shape, "has_table", False) and shape.has_table:
            yield _table_text(shape.table)


def _table_text(table) -> str:
    return "\n".join(" | ".join(cell.text for cell in row.cells) for row in table.rows)


# --- Plain text --------------------------------------------------------------


def _decode(data: bytes) -> str:
    if b"\x00" in data:
        raise UnreadableDocument("unsupported")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise UnreadableDocument("not_utf8") from None
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _split_text(text: str) -> list[str]:
    """Pages of about TEXT_PAGE_CHARS, broken between paragraphs where possible."""
    pages: list[str] = []
    current = ""
    for paragraph in re.split(r"\n{2,}", text):
        for piece in _split_long(paragraph):
            if current and len(current) + len(piece) + 2 > TEXT_PAGE_CHARS:
                pages.append(current)
                current = piece
            else:
                current = f"{current}\n\n{piece}" if current else piece
    if current.strip():
        pages.append(current)
    return pages


def _split_long(paragraph: str) -> Iterator[str]:
    while len(paragraph) > TEXT_PAGE_CHARS:
        window = paragraph[:TEXT_PAGE_CHARS]
        cut = max(window.rfind("\n"), window.rfind(" ")) + 1 or TEXT_PAGE_CHARS
        yield paragraph[:cut].rstrip()
        paragraph = paragraph[cut:]
    if paragraph.strip():
        yield paragraph

import io
import zipfile
from pathlib import Path

import docx
import pptx
import pytest
from PIL import Image

from ale.content import documents
from ale.content.documents import DocumentKind, UnreadableDocument, read_document
from ale.text import quote_key, words

FIXTURES = Path(__file__).parent / "fixtures"
NEURON = (FIXTURES / "neuron.pdf").read_bytes()


def scanned_pdf() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (400, 600), "white").save(output, "PDF")
    return output.getvalue()


def save(document) -> bytes:
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def test_pdf_pages_and_persian_words_in_reading_order():
    document = read_document(NEURON)
    assert document.kind is DocumentKind.PDF
    assert len(document.pages) == 3
    # PDFium alone gives "لصف" and "یلولس" here.
    assert "فصل" in document.pages[0] and "سلولی است که پیام عصبی را" in document.pages[0]
    assert "Sodium channels open first" in document.pages[1]


@pytest.mark.parametrize("name", ["persian_chromium.pdf", "persian_libreoffice.pdf"])
@pytest.mark.parametrize(
    "quote",
    [
        "سلام، اطلاعات کلاس لازم است",
        "میلیارد نورون دارد؛ عددی نزدیک به",
        "تغییر سریع ولتاژ غشا است و اعلامیه‌ها را لایه‌لایه بخوانید",
    ],
)
def test_true_quotes_are_found_in_pdfs_from_different_programs(name, quote):
    [page] = read_document((FIXTURES / name).read_bytes()).pages
    assert quote_key(quote) in quote_key(page)
    assert quote_key(quote + " نیست") not in quote_key(page)


def test_scan_has_pages_without_text():
    assert read_document(scanned_pdf()).pages == [""]


def test_page_image_and_slice():
    image = Image.open(io.BytesIO(documents.render_pdf_page(NEURON, 2)))
    assert image.format == "JPEG" and image.width == documents.PAGE_IMAGE_WIDTH
    part = read_document(documents.slice_pdf(NEURON, 2, 3)).pages
    assert len(part) == 2 and part[0].startswith("Action potential")


def test_word_keeps_paragraphs_and_tables_in_order():
    source = docx.Document()
    source.add_paragraph("قبل از جدول")
    table = source.add_table(rows=1, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "axon", "آکسون"
    source.add_paragraph("بعد از جدول")
    document = read_document(save(source))
    assert document.kind is DocumentKind.WORD
    assert document.pages == ["قبل از جدول\n\naxon | آکسون\n\nبعد از جدول"]


def test_slides_become_pages_with_notes():
    deck = pptx.Presentation()
    for title in ("اسلاید یک", "اسلاید دو"):
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = title
    slide.notes_slide.notes_text_frame.text = "یادداشت"
    document = read_document(save(deck))
    assert document.kind is DocumentKind.SLIDES
    assert document.pages == ["اسلاید یک", "اسلاید دو\nیادداشت"]


def test_text_is_split_between_paragraphs_without_losing_any():
    paragraphs = [f"{i} " + "word " * 150 for i in range(12)] + ["x" * 7000]
    pages = read_document("\n\n".join(paragraphs).encode()).pages
    assert len(pages) > 3
    assert max(map(len, pages)) <= documents.TEXT_PAGE_CHARS
    assert quote_key("".join(pages)) == quote_key("".join(paragraphs))


def zip_with(name: str, content: bytes) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, content)
    return output.getvalue()


@pytest.mark.parametrize(
    ("data", "code"),
    [
        ((FIXTURES / "encrypted.pdf").read_bytes(), "password"),
        (b"%PDF-1.4 junk", "damaged"),
        (zip_with("word/document.xml", b"<not-xml"), "damaged"),
        (b"PK\x03\x04 not a zip", "damaged"),
        (zip_with("xl/workbook.xml", b""), "unsupported"),
        ("سلام".encode("cp1256"), "not_utf8"),
        (b"\x89PNG\x00\x01", "unsupported"),
        (b"  \n\n ", "empty"),
    ],
)
def test_unreadable_files(data, code):
    with pytest.raises(UnreadableDocument) as error:
        read_document(data)
    assert error.value.code == code


def test_limits(monkeypatch):
    monkeypatch.setattr(documents, "MAX_PAGES", 2)
    with pytest.raises(UnreadableDocument, match="too_many_pages"):
        read_document(NEURON)
    monkeypatch.setattr(documents, "MAX_UNPACKED_BYTES", 1000)
    with pytest.raises(UnreadableDocument, match="too_large_unpacked"):
        read_document(zip_with("word/document.xml", b"0" * 2000))


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("كتاب علي", "کتاب علی"),
        ("می‌شود", "میشود"),
        ("۱۲٫۵", "12.5"),
        ("  Hello,   WORLD! ", "hello world"),
        ("مُدَرِّس", "مدرس"),
        ("ﻓﺼﻞ", "فصل"),
        ("Café", "café"),
    ],
)
def test_equal_answers(a, b):
    assert words(a) == words(b)


@pytest.mark.parametrize(("a", "b"), [("axon", "axons"), ("می شود", "نمی شود"), ("12", "21")])
def test_different_answers(a, b):
    assert words(a) != words(b)
    assert quote_key(a) != quote_key(b)

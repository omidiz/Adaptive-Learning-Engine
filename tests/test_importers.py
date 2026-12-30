import pytest

from ale.content.importers import ImportFailed, ParsedItem, SkippedRow, parse
from ale.engine.questions import QuestionType


def pairs(text: str) -> list[tuple[str, str]]:
    return [(item.prompt, item.answer) for item in parse(text.encode()).items]


@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_csv_delimiters(delimiter):
    assert pairs(f"front{delimiter}back\nneuron{delimiter}نورون\n") == [("neuron", "نورون")]


def test_csv_without_header_keeps_the_first_row():
    assert pairs("neuron,نورون\naxon,آکسون") == [("neuron", "نورون"), ("axon", "آکسون")]


def test_csv_persian_header_bom_crlf_and_quotes():
    text = '\ufeffسؤال,پاسخ\r\n"الف, ب","خط ۱\r\nخط ۲"\r\n'
    assert pairs(text) == [("الف, ب", "خط ۱\nخط ۲")]


def test_csv_keeps_markup_because_it_may_be_the_subject():
    assert pairs("<br> does what?,line break") == [("<br> does what?", "line break")]


def test_skipped_rows_report_their_line():
    result = parse(b'front,back\n"a\nb",1\n,2\n\nc,\n')
    assert [i.prompt for i in result.items] == ["a\nb"]
    assert result.skipped == [SkippedRow(4, "missing_prompt"), SkippedRow(6, "missing_answer")]


def test_anki_export_drops_metadata_columns_and_html():
    text = (
        "#separator:tab\n#html:true\n#guid column:1\n#notetype column:2\n#deck column:3\n"
        "#tags column:6\n"
        "x1\tBasic\tBio\t<b>Axon</b>&nbsp;is?\tCarries<br>signals [sound:a.mp3]\ttag1\n"
    )
    assert pairs(text) == [("Axon is?", "Carries\nsignals")]


def test_anki_hides_style_and_script_and_skips_image_questions():
    text = (
        "#separator:tab\n#html:true\n"
        "<style>b{}</style>Q\tA<script>alert(1)</script>\n"
        'What is <img src="x.png">?\tcat\n'
    )
    result = parse(text.encode())
    assert result.items == [ParsedItem("Q", "A")]
    assert result.skipped == [SkippedRow(4, "image_in_prompt")]


def test_anki_cloze_makes_one_item_per_number():
    text = "#separator:tab\n#html:false\n{{c1::Sodium::ion}} enters, {{c2::potassium}} leaves\t\n"
    assert parse(text.encode()).items == [
        ParsedItem("[ion] enters, potassium leaves", "Sodium", QuestionType.CLOZE),
        ParsedItem("Sodium enters, […] leaves", "potassium", QuestionType.CLOZE),
    ]


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"PK\x03\x04rest", "archive_not_supported"),
        ("سلام,hi".encode("cp1256"), "not_utf8"),
        (b"a,b\x00", "not_text"),
        (b'a,"never closed\nb,c\n', "malformed"),
        (b"#separator:banana\na\tb", "unknown_separator"),
    ],
)
def test_unreadable_files(data, code):
    with pytest.raises(ImportFailed) as error:
        parse(data)
    assert error.value.code == code

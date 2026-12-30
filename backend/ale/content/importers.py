"""Parse question/answer files: CSV, and Anki's "Notes in Plain Text" export.

Everything becomes plain text. HTML in Anki notes is stripped, not trusted.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from ale.engine.questions import QuestionType

MAX_ITEMS = 20_000
MAX_FIELD_CHARS = 5_000

_ANKI_SEPARATORS = {
    "tab": "\t",
    "comma": ",",
    "semicolon": ";",
    "pipe": "|",
    "colon": ":",
    "space": " ",
}
_ANKI_HEADER = re.compile(r"#([a-z ]+):(.*)")
_HEADER_NAMES = {
    ("prompt", "answer"),
    ("question", "answer"),
    ("front", "back"),
    ("سؤال", "پاسخ"),
    ("سوال", "پاسخ"),
    ("سؤال", "جواب"),
    ("سوال", "جواب"),
}
_CLOZE = re.compile(r"\{\{c(\d+)::(.*?)(?:::(.*?))?\}\}", re.DOTALL)
_SOUND = re.compile(r"\[sound:[^\]]*\]")
_IMAGE = re.compile(r"<img\b", re.IGNORECASE)


class ImportFailed(Exception):
    """The file as a whole cannot be read. `code` is stable, for the UI to translate."""

    def __init__(self, code: str, line: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.line = line


@dataclass(frozen=True)
class ParsedItem:
    prompt: str
    answer: str
    question_type: QuestionType = QuestionType.RECALL
    choices: tuple[str, ...] = ()
    accepted_answers: tuple[str, ...] = ()
    explanation: str | None = None
    document_id: int | None = None
    source_page: int | None = None
    source_quote: str | None = None


@dataclass(frozen=True)
class SkippedRow:
    line: int
    reason: str


@dataclass
class ParsedFile:
    items: list[ParsedItem] = field(default_factory=list)
    skipped: list[SkippedRow] = field(default_factory=list)


def parse(data: bytes) -> ParsedFile:
    if data.startswith(b"PK\x03\x04"):
        # .apkg, .colpkg and .xlsx are all zip archives.
        raise ImportFailed("archive_not_supported")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportFailed("not_utf8") from None
    if "\x00" in text:
        raise ImportFailed("not_text")

    # Normalised so that header lines and csv line numbers agree.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    headers, body, header_lines = _split_anki_headers(text)
    is_anki = bool(headers)
    if is_anki:
        name = headers.get("separator", "tab").strip()
        delimiter = _ANKI_SEPARATORS.get(name.lower(), name)
        if len(delimiter) != 1:
            raise ImportFailed("unknown_separator")
    else:
        delimiter = _guess_delimiter(body)
    metadata_columns = {
        int(value) - 1
        for key, value in headers.items()
        if key.endswith(" column") and value.strip().isdigit()
    }
    is_html = headers.get("html", "false").strip().lower() == "true"

    result = ParsedFile()
    # strict: an unclosed quote is an error instead of swallowing the rest of the file.
    reader = csv.reader(io.StringIO(body, newline=""), delimiter=delimiter, strict=True)
    line = header_lines + 1
    try:
        for index, row in enumerate(reader):
            start, line = line, header_lines + reader.line_num + 1
            if not any(cell.strip() for cell in row):
                continue
            if index == 0 and not is_anki and _is_header(row):
                continue
            cells = [cell for i, cell in enumerate(row) if i not in metadata_columns]
            _add_row(result, cells, start, is_html)
            if len(result.items) > MAX_ITEMS:
                raise ImportFailed("too_many_items")
    except csv.Error:
        raise ImportFailed("malformed", line) from None
    return result


def _split_anki_headers(text: str) -> tuple[dict[str, str], str, int]:
    headers: dict[str, str] = {}
    lines = text.split("\n")
    count = 0
    while count < len(lines) and (match := _ANKI_HEADER.fullmatch(lines[count])):
        headers[match[1]] = match[2]
        count += 1
    return headers, "\n".join(lines[count:]), count


def _guess_delimiter(body: str) -> str:
    first_line = next((line for line in body.split("\n") if line.strip()), "")
    return max(",;\t", key=first_line.count)


def _is_header(row: list[str]) -> bool:
    return tuple(cell.strip().lower() for cell in row[:2]) in _HEADER_NAMES


def _add_row(result: ParsedFile, cells: list[str], line: int, is_html: bool) -> None:
    prompt = cells[0] if cells else ""
    answer = cells[1] if len(cells) > 1 else ""

    if is_html:
        if _IMAGE.search(prompt):
            # The picture is usually the question, so its text alone would mislead.
            result.skipped.append(SkippedRow(line, "image_in_prompt"))
            return
        prompt, answer = _html_to_text(prompt), _html_to_text(answer)
    prompt, answer = prompt.strip(), answer.strip()

    items = _cloze_items(prompt) if _CLOZE.search(prompt) else [ParsedItem(prompt, answer)]

    for item in items:
        if not item.prompt:
            result.skipped.append(SkippedRow(line, "missing_prompt"))
        elif not item.answer:
            result.skipped.append(SkippedRow(line, "missing_answer"))
        elif max(len(item.prompt), len(item.answer)) > MAX_FIELD_CHARS:
            result.skipped.append(SkippedRow(line, "too_long"))
        else:
            result.items.append(item)


def _cloze_items(text: str) -> list[ParsedItem]:
    """One item per cloze number, as Anki does; the other gaps are shown filled in."""
    items = []
    for number in sorted({int(m[1]) for m in _CLOZE.finditer(text)}):

        def fill(match: re.Match[str], number: int = number) -> str:
            if int(match[1]) != number:
                return match[2]
            return f"[{match[3] or '…'}]"

        answers = [m[2].strip() for m in _CLOZE.finditer(text) if int(m[1]) == number]
        items.append(ParsedItem(_CLOZE.sub(fill, text), " / ".join(answers), QuestionType.CLOZE))
    return items


class _TextExtractor(HTMLParser):
    _BREAKS = frozenset({"br", "div", "p", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"})
    _HIDDEN = frozenset({"style", "script"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._HIDDEN:
            self._hidden_depth += 1
        elif tag in self._BREAKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._HIDDEN and self._hidden_depth:
            self._hidden_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self._hidden_depth:
            self.parts.append(data)


def _html_to_text(html: str) -> str:
    extractor = _TextExtractor()
    extractor.feed(html)
    extractor.close()
    text = _SOUND.sub("", "".join(extractor.parts)).replace("\xa0", " ")
    lines = (line.strip() for line in text.split("\n"))
    return re.sub(r"\n{2,}", "\n", "\n".join(lines)).strip()

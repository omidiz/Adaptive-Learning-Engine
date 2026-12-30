"""Automatic checks on generated questions.

They prove that a quote is really in the material and that a question can work. They
cannot prove that the answer is right, which is why a person approves each question.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from ale.engine.questions import QuestionType, is_expression
from ale.text import quote_key, words

# A scanned page may still carry a page number or a watermark as text.
MIN_PAGE_LETTERS = 40
# Shorter quotes could be on the page by chance.
MIN_QUOTE_LETTERS = 8
# With this few quotes found, the text layer is broken rather than every quote invented.
MIN_FOUND_SHARE = 0.3
MIN_QUOTES_TO_JUDGE = 5

BLANK = "[…]"


class Verification(StrEnum):
    FOUND = "found"
    NOT_FOUND = "not_found"
    UNCHECKED = "unchecked"  # the page is a scan, or its text layer is unusable


@dataclass(frozen=True)
class QuoteCheck:
    verification: Verification
    page: int


def has_text(page: str) -> bool:
    return len(quote_key(page)) >= MIN_PAGE_LETTERS


def check_quotes(claims: Sequence[tuple[int, str]], pages: dict[int, str]) -> list[QuoteCheck]:
    """Find each (page, quote) in `pages`.

    A quote found on another page is still genuine, so only its page is corrected.
    """
    keys = {number: quote_key(text) for number, text in pages.items()}
    checks = [_check_quote(page, quote_key(quote), keys) for page, quote in claims]

    judged = [c for c in checks if c.verification is not Verification.UNCHECKED]
    found = sum(c.verification is Verification.FOUND for c in judged)
    if len(judged) >= MIN_QUOTES_TO_JUDGE and found < MIN_FOUND_SHARE * len(judged):
        return [
            QuoteCheck(Verification.UNCHECKED, c.page)
            if c.verification is Verification.NOT_FOUND
            else c
            for c in checks
        ]
    return checks


def _check_quote(claimed: int, quote: str, pages: dict[int, str]) -> QuoteCheck:
    nearest = sorted(pages, key=lambda number: (abs(number - claimed), number))
    page = nearest[0]
    if len(quote) >= MIN_QUOTE_LETTERS:
        for number in nearest:
            if quote in pages[number]:
                return QuoteCheck(Verification.FOUND, number)
        for number in nearest:  # a sentence that continues on the next page
            if quote in pages[number] + pages.get(number + 1, ""):
                return QuoteCheck(Verification.FOUND, number)
    if len(pages[page]) < MIN_PAGE_LETTERS:
        return QuoteCheck(Verification.UNCHECKED, page)
    return QuoteCheck(Verification.NOT_FOUND, page)


def normalise_blank(prompt: str) -> str:
    return re.sub(r"\[\s*(?:\.{3}|…)\s*\]|_{3,}", BLANK, prompt)


def find_problem(
    question_type: QuestionType,
    allowed: Sequence[QuestionType],
    prompt: str,
    answer: str,
    choices: Sequence[str],
) -> str | None:
    """A stable code for why the question cannot work, or None."""
    if not prompt.strip() or not answer.strip():
        return "empty"
    if question_type not in allowed:
        return "type_not_allowed"
    if question_type is QuestionType.MULTIPLE_CHOICE:
        if answer not in choices:
            return "answer_not_in_choices"
        if not 3 <= len(choices) <= 6 or len({c.strip() for c in choices}) < len(choices):
            return "bad_choices"
    if question_type is QuestionType.CLOZE:
        if not re.search(r"\[…[^\]]*\]", prompt):
            return "no_blank"
        gap_free = f" {words(prompt)} "
        if len(words(answer)) > 2 and f" {words(answer)} " in gap_free:
            return "answer_in_prompt"
    if question_type is QuestionType.EXPRESSION and not is_expression(answer):
        return "not_an_expression"
    return None


def closes_cycle(edges: set[tuple[int, int]], prerequisite: int, concept: int) -> bool:
    """Whether adding prerequisite -> concept would make a concept its own prerequisite."""
    stack, seen = [concept], set()
    while stack:
        current = stack.pop()
        if current == prerequisite:
            return True
        if current not in seen:
            seen.add(current)
            stack += [after for before, after in edges if before == current]
    return False

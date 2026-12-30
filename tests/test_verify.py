import pytest

from ale.content.verify import (
    Verification,
    check_quotes,
    closes_cycle,
    find_problem,
    has_text,
    normalise_blank,
)
from ale.engine.questions import QuestionType

PAGES = {
    5: "آکسون پیام را از جسم سلولی دور می‌کند و دندریت‌ها پیام را دریافت می‌کنند. Sodium channels",
    6: "open first and depolarize the membrane; potassium channels open later.",
    7: "7",  # a scan with a printed page number
}
FOUND, NOT_FOUND, UNCHECKED = Verification


def check(page, quote):
    [result] = check_quotes([(page, quote)], PAGES)
    return result.verification, result.page


@pytest.mark.parametrize(
    ("claim", "expected"),
    [
        ((5, "آكسون پيام را از جسم سلولي دور ميكند"), (FOUND, 5)),
        ((6, "potassium  channels\nopen LATER"), (FOUND, 6)),
        ((7, "potassium channels open later"), (FOUND, 6)),  # genuine, wrong page
        ((5, "Sodium channels open first"), (FOUND, 5)),  # continues on the next page
        ((6, "potassium channels open first"), (NOT_FOUND, 6)),
        ((6, "open"), (NOT_FOUND, 6)),  # too short to prove anything
        ((7, "anything a scan might say"), (UNCHECKED, 7)),
        ((99, "potassium channels open later"), (FOUND, 6)),
        ((99, "this was never written"), (UNCHECKED, 7)),
    ],
)
def test_check_quote(claim, expected):
    assert check(*claim) == expected


def test_broken_text_layer_is_not_blamed_on_the_quotes():
    pages = {1: "ÕÞ×ø" * 30 + "abcdefgh" * 10}
    results = check_quotes([(1, f"a real sentence number {i}") for i in range(6)], pages)
    assert {r.verification for r in results} == {UNCHECKED}
    # A few invented quotes among genuine ones stay rejected.
    claims = [(6, "potassium channels open later")] * 4 + [(6, "invented by the model")] * 2
    results = check_quotes(claims, PAGES)
    assert [r.verification for r in results] == [FOUND] * 4 + [NOT_FOUND] * 2


def test_has_text():
    assert has_text(PAGES[6]) and not has_text(PAGES[7]) and not has_text("")


ALL = tuple(QuestionType)


@pytest.mark.parametrize(
    ("question", "problem"),
    [
        ((QuestionType.RECALL, "Why?", "Because."), None),
        ((QuestionType.RECALL, " ", "Because."), "empty"),
        ((QuestionType.CLOZE, "[…] opens first", "Sodium"), None),
        ((QuestionType.CLOZE, "[… ion] opens first", "Sodium"), None),
        ((QuestionType.CLOZE, "Sodium opens first", "Sodium"), "no_blank"),
        ((QuestionType.CLOZE, "[…] means sodium enters", "Sodium"), "answer_in_prompt"),
        ((QuestionType.EXPRESSION, "Derivative of x^2?", "2x"), None),
        ((QuestionType.EXPRESSION, "Derivative?", "two times x"), "not_an_expression"),
        ((QuestionType.MULTIPLE_CHOICE, "?", "a", ["a", "b", "c"]), None),
        ((QuestionType.MULTIPLE_CHOICE, "?", "a", ["b", "c", "d"]), "answer_not_in_choices"),
        ((QuestionType.MULTIPLE_CHOICE, "?", "a", ["a", "b", "b "]), "bad_choices"),
        ((QuestionType.MULTIPLE_CHOICE, "?", "a", ["a", "b"]), "bad_choices"),
    ],
)
def test_find_problem(question, problem):
    question_type, prompt, answer, *choices = question
    assert find_problem(question_type, ALL, prompt, answer, *choices or [[]]) == problem


def test_type_outside_the_pack_is_a_problem():
    allowed = (QuestionType.RECALL,)
    assert find_problem(QuestionType.EXPRESSION, allowed, "?", "1", []) == "type_not_allowed"


def test_blanks():
    assert normalise_blank("a [...] b ____ c [ … ]") == "a […] b […] c […]"


def test_cycles():
    edges = {(1, 2), (2, 3)}
    assert closes_cycle(edges, 3, 1)
    assert closes_cycle(edges, 1, 1)
    assert not closes_cycle(edges, 1, 3)

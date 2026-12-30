import time

import pytest

from ale.engine.questions import QuestionType, check_answer, equivalent, is_expression


def check(question_type, answer, typed, accepted=(), is_code=False):
    return check_answer(question_type, answer, list(accepted), typed, is_code=is_code)


@pytest.mark.parametrize(
    ("answer", "typed", "expected"),
    [
        ("انتقال‌دهنده‌ی عصبی", "انتقالدهندهی عصبي", True),
        ("Sodium", " sodium. ", True),
        ("-70 mV", "۷۰ mV", False),
        ("-70 mV", "−۷۰mv", True),
        ("86,000", "86000", True),
        ("3.5", "3 5", False),
        ("sodium", "potassium", False),
        ("sodium", "   ", None),
    ],
)
def test_cloze(answer, typed, expected):
    assert check(QuestionType.CLOZE, answer, typed) is expected


def test_accepted_alternatives():
    assert check(QuestionType.CLOZE, "sodium", "Na+", accepted=["Na+"])


def test_recall_is_left_to_the_learner():
    assert check(QuestionType.RECALL, "a", "a") is None


def test_multiple_choice_is_exact():
    assert check(QuestionType.MULTIPLE_CHOICE, "x > 1", "x > 1")
    assert check(QuestionType.MULTIPLE_CHOICE, "x > 1", "x < 1") is False


@pytest.mark.parametrize(
    ("answer", "typed", "expected"),
    [
        ("[3, 2, 1]", "[3,2,1]\n", True),
        ("a\nb", "a  \r\nb", True),
        ("1 2", "12", False),
        ("True", "true", False),
    ],
)
def test_code_output(answer, typed, expected):
    assert check(QuestionType.CODE_OUTPUT, answer, typed) is expected


def test_cloze_in_code_keeps_operators():
    assert check(QuestionType.CLOZE, "x+1", "x-1", is_code=True) is False
    assert check(QuestionType.CLOZE, "+=", "-=") is False
    assert check(QuestionType.CLOZE, "+=", "+=")


@pytest.mark.parametrize(
    ("expected", "typed"),
    [
        ("2*x + 2", "2(x+1)"),
        ("(x+1)*(x-1)", "x^2 − 1"),
        ("sin(x)^2 + cos(x)^2", "1"),
        ("y = 2x", "2*x"),
        ("cos(x)", "sin(x + π/2)"),
        ("1/3", "0.333"),
        ("5/2", "۲٫۵"),
        ("e^(2x)", "exp(x)^2"),
        ("x^3/3 + C", "C + (1/3)x^3"),
        ("1/x", "x^-1"),
    ],
)
def test_equivalent_expressions(expected, typed):
    assert equivalent(expected, typed) is True


@pytest.mark.parametrize(
    ("expected", "typed"),
    [
        ("2x", "3x"),
        ("x", "abs(x)"),
        ("1/3", "0.34"),
        ("x^3/3 + C", "x^3/3"),
        ("x^2", "2^x"),
        ("x", "y"),
    ],
)
def test_different_expressions(expected, typed):
    assert equivalent(expected, typed) is False


@pytest.mark.parametrize(
    "hostile",
    [
        "__import__('os').system('true')",
        "().__class__",
        "[x for x in (1,)]",
        "lambda: 1",
        "open('x')",
        "sin",
        "x if x else 1",
        "'a'*9",
        "(" * 199,
        "x" * 201,
        "",
        "True",
    ],
)
def test_anything_but_arithmetic_is_refused(hostile):
    assert not is_expression(hostile)
    assert equivalent("x", hostile) is None


def test_huge_powers_are_harmless():
    start = time.perf_counter()
    assert equivalent("1", "9**9**9**9**9") is None
    assert time.perf_counter() - start < 0.5

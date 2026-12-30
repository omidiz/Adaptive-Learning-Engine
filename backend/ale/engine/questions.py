"""Question types, and checking a typed answer without a language model.

A check only suggests a grade. The learner decides, because every rule here has
cases it gets wrong.
"""

import ast
import cmath
import operator
import random
import re
from collections.abc import Callable
from enum import StrEnum

from ale.text import words


class QuestionType(StrEnum):
    RECALL = "recall"
    CLOZE = "cloze"
    MULTIPLE_CHOICE = "multiple_choice"
    CODE_OUTPUT = "code_output"
    EXPRESSION = "expression"


def check_answer(
    question_type: QuestionType, answer: str, accepted: list[str], typed: str, *, is_code: bool
) -> bool | None:
    """Whether `typed` is right, or None when only a person can tell."""
    if question_type is QuestionType.RECALL or not typed.strip():
        return None
    expected = [answer, *accepted]
    if question_type is QuestionType.MULTIPLE_CHOICE:
        return typed == answer
    if question_type is QuestionType.EXPRESSION:
        results = [equivalent(option, typed) for option in expected]
        return True if True in results else None if None in results else False
    # In code, punctuation carries the meaning: x+1 is not x-1.
    comparable = _code if is_code or question_type is QuestionType.CODE_OUTPUT else words
    if any(comparable(option) == "" for option in expected):
        comparable = _code
    return comparable(typed) in {comparable(option) for option in expected}


def _code(text: str) -> str:
    lines = (line.rstrip() for line in text.strip().splitlines())
    return "\n".join(re.sub(r",\s+", ",", line) for line in lines)


# --- Mathematical expressions -------------------------------------------------

MAX_EXPRESSION_CHARS = 200
_SAMPLES = 12
_MIN_USABLE_SAMPLES = 4

_OPERATORS: dict[type[ast.AST], Callable] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_FUNCTIONS: dict[str, Callable] = {
    name: getattr(cmath, name)
    for name in ("sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh", "tanh", "exp", "sqrt")
} | {"ln": cmath.log, "log": cmath.log, "abs": lambda z: complex(abs(z))}
_CONSTANTS = {"pi": complex(cmath.pi), "e": complex(cmath.e)}
_SYMBOLS = str.maketrans({"^": "**", "×": "*", "·": "*", "÷": "/", "−": "-", "٫": ".", "π": "(pi)"})


class _NotAnExpression(Exception):
    pass


def is_expression(text: str) -> bool:
    try:
        _parse(text)
    except _NotAnExpression:
        return False
    return True


def equivalent(expected: str, typed: str) -> bool | None:
    """Compare two expressions by their values at random points.

    Nothing is executed: only the listed operators and functions are evaluated, on
    floating-point numbers, so hostile input can neither run code nor grow huge.
    """
    try:
        left, right = _parse(expected), _parse(typed)
    except _NotAnExpression:
        return None
    names = sorted(_names(left) | _names(right))
    # A rounded decimal is as right as the digits it was written with.
    decimals = re.findall(r"\.(\d+)", typed.translate(_SYMBOLS))
    tolerance = 0.5 * 10.0 ** -max(map(len, decimals)) if decimals and not names else 0.0

    rng = random.Random(0)
    usable = 0
    for _ in range(_SAMPLES):
        point = {name: complex(rng.uniform(-3, 3)) for name in names}
        try:
            a, b = _evaluate(left, point), _evaluate(right, point)
        except (ArithmeticError, ValueError):
            continue
        if not (cmath.isfinite(a) and cmath.isfinite(b)):
            continue
        usable += 1
        if abs(a - b) > max(tolerance * (1 + 1e-9), 1e-7 * max(1.0, abs(a), abs(b))):
            return False
    return True if usable >= _MIN_USABLE_SAMPLES else None


def _parse(text: str) -> ast.expr:
    if len(text) > MAX_EXPRESSION_CHARS:
        raise _NotAnExpression
    # "y = 2x" and "2x" are the same answer.
    text = text.rsplit("=", 1)[-1].translate(_SYMBOLS)
    text = "".join(str(int(c)) if c.isdecimal() else c for c in text)
    # Implied multiplication: 2x, 2(x+1), (x+1)(x-1), (x+1)y.
    text = re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(?=[^\W\d]|\()", r"\1*", text)
    text = re.sub(r"\)\s*(?=[\w(])", ")*", text)
    try:
        tree = ast.parse(text.strip(), mode="eval").body
        _validate(tree)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise _NotAnExpression from None
    return tree


def _validate(node: ast.expr) -> None:
    match node:
        case ast.Constant(value=int() | float()) if not isinstance(node.value, bool):
            pass
        case ast.Name(id=name) if name not in _FUNCTIONS:
            pass
        case ast.UnaryOp(op=op, operand=operand) if type(op) in _OPERATORS:
            _validate(operand)
        case ast.BinOp(op=op, left=left, right=right) if type(op) in _OPERATORS:
            _validate(left)
            _validate(right)
        case ast.Call(func=ast.Name(id=name), args=[argument], keywords=[]) if name in _FUNCTIONS:
            _validate(argument)
        case _:
            raise _NotAnExpression


def _names(tree: ast.expr) -> set[str]:
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    return names - _FUNCTIONS.keys() - _CONSTANTS.keys()


def _evaluate(node: ast.expr, point: dict[str, complex]) -> complex:
    match node:
        case ast.Constant(value=value):
            return complex(value)
        case ast.Name(id=name):
            return point[name] if name in point else _CONSTANTS[name]
        case ast.UnaryOp(op=op, operand=operand):
            return _OPERATORS[type(op)](_evaluate(operand, point))
        case ast.BinOp(op=op, left=left, right=right):
            return _OPERATORS[type(op)](_evaluate(left, point), _evaluate(right, point))
        case ast.Call(func=ast.Name(id=name), args=[argument]):
            return _FUNCTIONS[name](_evaluate(argument, point))
    raise AssertionError("unreachable: _validate accepted an unknown node")

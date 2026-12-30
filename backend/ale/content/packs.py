"""What differs between subjects when writing questions."""

from dataclasses import dataclass

from ale.db.models import Domain
from ale.engine.questions import QuestionType


@dataclass(frozen=True)
class Pack:
    version: str
    """Stored with every job. Change it whenever the guidance changes, so that measured
    quality always belongs to one text."""

    types: tuple[QuestionType, ...]
    guidance: str


PACKS: dict[Domain, Pack] = {
    Domain.LANGUAGE: Pack(
        version="language-1",
        types=(QuestionType.CLOZE, QuestionType.RECALL, QuestionType.MULTIPLE_CHOICE),
        guidance="""\
The learner is a Persian speaker studying English.
- Teach words, collocations and grammar as the material uses them. Skip names and very common words.
- cloze: a full English sentence with the target word removed. The sentence must allow only one \
natural answer; if a synonym also fits, put it in accepted_answers or add a hint: [… hint].
- recall: ask for the meaning in context, or for a translation in either direction. Write \
meanings in Persian.
- multiple_choice: for grammar or for words that are easily confused.""",
    ),
    Domain.SCIENCE: Pack(
        version="science-1",
        types=(QuestionType.RECALL, QuestionType.CLOZE, QuestionType.MULTIPLE_CHOICE),
        guidance="""\
- Prefer questions about mechanism, cause, function and comparison over isolated facts.
- recall: answerable in one or two sentences. Ask for one thing; never "explain everything about".
- cloze: remove a key term or a number with its unit.
- multiple_choice: wrong options must be plausible to someone who half remembers, and clearly \
wrong according to the material.""",
    ),
    Domain.PROGRAMMING: Pack(
        version="programming-1",
        types=(QuestionType.CODE_OUTPUT, QuestionType.CLOZE, QuestionType.RECALL),
        guidance="""\
- code_output: a short, complete, deterministic program and the question what it prints. No \
input, time, randomness, files or network. Trace it line by line before writing the answer, \
which is the exact output.
- cloze: code with one token or expression removed, where only one completion is right.
- recall: find the bug, explain a behaviour, or say when to use something.
- Keep the line breaks and indentation of code.""",
    ),
    Domain.MATH: Pack(
        version="math-1",
        types=(QuestionType.EXPRESSION, QuestionType.RECALL),
        guidance="""\
- expression: a problem whose answer is one number or one formula. Solve it, then check the \
result by a second route before writing it.
- Write formulas as plain text: x^2, sqrt(x), sin(x), pi, 3*x/4. Use ln for the natural \
logarithm. An answer may use only + - * / ^, parentheses, numbers, variables and the functions \
sin cos tan asin acos atan sinh cosh tanh exp ln sqrt abs.
- recall: definitions, conditions of a theorem, or why a step is valid.""",
    ),
}

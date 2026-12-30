"""Comparing text that people, models and PDF extractors write differently."""

import re
import unicodedata

_LETTERS = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ة": "ه", "ۀ": "ه", "أ": "ا", "إ": "ا"})


def _fold(text: str) -> str:
    """Lower case, ASCII digits, Persian forms of ی and ک, no diacritics or tatweel."""
    # NFKC turns Arabic presentation forms, common in PDFs, into plain letters.
    text = unicodedata.normalize("NFKC", text).casefold().translate(_LETTERS)
    text = "".join(
        str(unicodedata.digit(c)) if c.isdigit() and unicodedata.digit(c, None) is not None else c
        for c in unicodedata.normalize("NFD", text)
        if not unicodedata.combining(c) and c != "ـ"
    )
    return unicodedata.normalize("NFC", text)


def words(text: str) -> str:
    """For comparing answers: words separated by single spaces, without punctuation.

    A zero-width non-joiner counts as nothing, so «می‌شود» equals «میشود».
    """
    text = _fold(text).replace("\u200c", "")
    return " ".join(re.findall(r"\w+", text))


def quote_key(text: str) -> str:
    """For finding a quote on a page: only letters and digits, in order.

    PDF extraction loses or invents spaces, line breaks and punctuation, and some
    PDFs swap the two letters of «لا»; none of that means the quote is wrong.
    """
    return re.sub(r"[\W_]+", "", _fold(text)).replace("لا", "ال")

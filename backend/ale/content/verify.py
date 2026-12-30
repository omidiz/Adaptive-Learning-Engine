"""Automatic checks on generated questions."""

from ale.text import quote_key

# A scanned page may still carry a page number or a watermark as text.
MIN_PAGE_LETTERS = 40


def has_text(page: str) -> bool:
    return len(quote_key(page)) >= MIN_PAGE_LETTERS

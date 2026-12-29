"""Removes unsafe characters from texts that Macs and people send.

Anybody with the code of a company can add an invented Mac with any name. The name appears in messages, tables
and questions to language models, so it may contain only characters that have no special meaning there.
"""

import re
import unicodedata

ALLOWED_SIGNS = " .,'’&()_+-"  # noqa: RUF001


def plain(text: str) -> str:
    """Keeps letters, digits and a few punctuation marks. Removes line breaks, brackets, links and
    formulas."""
    kept = (sign if unicodedata.category(sign)[0] in "LMN" or sign in ALLOWED_SIGNS else " " for sign in text)
    return " ".join("".join(kept).split()).lstrip("+-=@ ")


def word(text: str) -> str:
    """Keeps the characters of versions and models, such as 26.2 or Mac16,10."""
    return re.sub(r"[^A-Za-z0-9.,+-]", "", text)[:30].lstrip("+-,.")


def lines(text: str) -> str:
    """Keeps line breaks and removes invisible characters, which could reorder or hide words from the
    person who approves a proposal."""
    kept = (sign for sign in text.replace("\r\n", "\n") if sign in "\n\t" or unicodedata.category(sign)[0] != "C")
    return "".join(kept).strip()

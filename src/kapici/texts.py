"""The texts Kapici shows, in English or Turkish.

The code holds the English text; `turkish.TURKISH` holds the Turkish one for each of them.
"""

from __future__ import annotations

from typing import Literal

from kapici.turkish import TURKISH

Language = Literal["tr", "en"]

_language: Language = "en"


def use(language: Language) -> None:
    global _language
    _language = language


def current() -> Language:
    return _language


def mark(text: str) -> str:
    """Mark a constant for translation; `t` translates it when it is shown."""
    return text


def t(text: str, /, **values: object) -> str:
    """`text` in the current language, with `{name}` replaced by the value of that name."""
    chosen = TURKISH.get(text, text) if _language == "tr" else text
    return chosen.format(**values)

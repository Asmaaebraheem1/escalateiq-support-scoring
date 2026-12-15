"""Text preparation for Egyptian-Arabic support messages.

Two different normalisations are needed and mixing them up is the most common
bug in Arabic keyword matching:

* ``clean``   -> aggressive, used before storing / showing / sending to the model
* ``match_form`` -> aggressive, used only for keyword lookups (same output here,
  kept separate so the matching rules can evolve without touching what the
  agent reads on screen)
"""

from __future__ import annotations

import re

_DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]")
_TATWEEL = "\u0640"
_WHITESPACE = re.compile(r"\s+")
_LETTER_RUN = re.compile(r"([^\W\d_])\1{2,}")
_ARABIC_NEAR = re.compile(r"[\u0621-\u064A]")


def _ARABIC_LETTER(value: str) -> bool:
    return bool(value and _ARABIC_NEAR.match(value))
_ASCII_UPPER = re.compile(r"[A-Z]+")
_ARABIC_TO_ASCII = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

# Two letters are always written in more than one way in Egypt; unify them so
# a single keyword covers every spelling.
_LETTER_FOLDING = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ة": "ه",
        "ى": "ي",
        "ؤ": "و",
        "ئ": "ي",
    }
)
_PUNCTUATION = str.maketrans("", "", "،؛؟!")


def normalize(text: str) -> str:
    """Unify spelling variants, digits, diacritics and whitespace."""
    text = (text or "").translate(_ARABIC_TO_ASCII)
    text = _DIACRITICS.sub("", text)
    text = text.replace(_TATWEEL, "")
    text = text.translate(_LETTER_FOLDING)
    text = text.translate(_PUNCTUATION)
    return _WHITESPACE.sub(" ", text).strip()


def clean(text: str) -> str:
    """Normalised, lower-cased, de-duplicated text — the canonical stored form."""
    text = normalize(text)
    text = _ASCII_UPPER.sub(lambda m: m.group(0).lower(), text)
    text = _LETTER_RUN.sub(r"\1", text)  # "زززززفت" -> "زفت"
    return _WHITESPACE.sub(" ", text).strip()


def match_form(text: str) -> str:
    """Form used for keyword lookups (identical today, separate on purpose)."""
    return clean(text)


def _standalone(needle: str, haystack: str) -> bool:
    """True when ``needle`` occurs as its own word, not inside another word.

    Needed for very short keywords: «سئ» folds to «سي» and was matching inside
    «بسيطه», giving 20 undeserved points to a happy review.
    """
    start = 0
    while True:
        index = haystack.find(needle, start)
        if index < 0:
            return False
        before = haystack[index - 1] if index > 0 else ""
        after = haystack[index + len(needle)] if index + len(needle) < len(haystack) else ""
        if _ARABIC_LETTER(before) or _ARABIC_LETTER(after):
            start = index + 1
            continue
        return True


def hits_in(haystack: str, keywords: list[str]) -> list[str]:
    """Return every keyword found in ``haystack``, in the order given."""
    prepared = match_form(haystack)
    found: list[str] = []
    for word in keywords:
        needle = match_form(word)
        if not needle:
            continue
        if len(needle) <= 2:
            if _standalone(needle, prepared):
                found.append(word)
        elif needle in prepared:
            found.append(word)
    return found


def has_any(haystack: str, keywords: list[str]) -> bool:
    return bool(hits_in(haystack, keywords))


def word_count(text: str) -> int:
    return len([w for w in _WHITESPACE.split(text or "") if w])


def is_arabic(text: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", text or ""))

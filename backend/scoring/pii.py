"""PII redaction, applied *before* persistence and *before* any model call.

Only the count per entity type is kept; the value itself never reaches the
database, the logs or the provider.
"""

from __future__ import annotations

import re

# Order matters: the narrowest patterns run first so a 14-digit national ID
# is not swallowed by the wider card-number rule.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("iban", re.compile(r"\bEG\d{2}[0-9A-Z]{20,}\b")),
    ("national_id", re.compile(r"\b\d{14}\b")),
    ("card", re.compile(r"\b(?:\d[ -]?){13,19}\b")),
    ("phone", re.compile(r"(?:\+?20|0)?1[0125]\d{8}\b")),
    ("phone", re.compile(r"\+\d{9,15}\b")),
    ("email", re.compile(r"[\w.+-]+@[\w-]+\.[\w.]{2,}")),
]

_PLACEHOLDER = {
    "iban": "[IBAN]",
    "card": "[CARD]",
    "national_id": "[ID]",
    "phone": "[PHONE]",
    "email": "[EMAIL]",
}


def redact(text: str) -> tuple[str, dict[str, int]]:
    """Return ``(redacted_text, counts_per_entity)``."""
    output = text or ""
    counts: dict[str, int] = {}
    for entity, pattern in _PATTERNS:
        output, replaced = pattern.subn(_PLACEHOLDER[entity], output)
        if replaced:
            counts[entity] = counts.get(entity, 0) + replaced
    return output, counts


def carries_no_pii(text: str) -> bool:
    redacted, counts = redact(text)
    return not counts and redacted == text

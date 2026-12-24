"""Remove private data before anything is stored or hashed.

Rules must be idempotent: redacting text twice gives the same text as redacting it once.
Replay depends on that. The agent sees redacted values during replay, builds its next
request from them, and that request must hash the same as the original one did.
"""

import re
from typing import Any

SECRET_KEYS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "authorization",
        "card_number",
        "cvv",
        "ssn",
    }
)

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_CARD = re.compile(r"(?<![\w.])\d(?:[ -]?\d){12,18}(?![\w.]*\d)")
# Tool results usually reach the model as JSON text, so secret keys are matched there too.
_SECRET_IN_JSON_TEXT = re.compile(
    r'("(?:' + "|".join(sorted(SECRET_KEYS)) + r')"\s*:\s*)'
    r'("(?:[^"\\]|\\.)*"|-?\d[\d.eE+-]*|true|false)',
    re.IGNORECASE,
)


def _passes_luhn(digits: str) -> bool:
    total = 0
    for position, char in enumerate(reversed(digits)):
        value = int(char)
        if position % 2:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def _card(match: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", match.group())
    return "[CARD]" if _passes_luhn(digits) else match.group()


def redact_text(text: str) -> str:
    text = _SECRET_IN_JSON_TEXT.sub(r'\1"[REDACTED]"', text)
    text = _EMAIL.sub("[EMAIL]", text)
    return _CARD.sub(_card, text)


def redact(value: Any) -> Any:
    """Return a copy of a JSON value with private data replaced by placeholders."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, dict):
        return {
            redact_text(key): (
                "[REDACTED]"
                if key.lower() in SECRET_KEYS and isinstance(item, str | int | float)
                else redact(item)
            )
            for key, item in value.items()
        }
    return value

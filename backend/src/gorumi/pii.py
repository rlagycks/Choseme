"""PII detection and masking applied before persisting user-submitted text."""
from __future__ import annotations

import re

_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![A-Za-z0-9])"
)
_CARD_RE = re.compile(
    r"(?<!\d)(?:\d{4}(?:[-\s]?\d{4}){3}|\d{4}[-\s]\d{6}[-\s]\d{5})(?!\d)"
)
_RRN_RE = re.compile(r"(?<!\d)\d{6}-?[1-4]\d{6}(?!\d)")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+82[-\s.]?0?(?:1\d|2|[3-6]\d|70)|01\d|02|0[3-6]\d|070|050\d)"
    r"[-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)"
)

_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (_EMAIL_RE, "[이메일]"),
    (_CARD_RE, "[결제정보]"),
    (_RRN_RE, "[개인정보]"),
    (_PHONE_RE, "[연락처]"),
)


def mask_pii(text: str | None) -> str | None:
    """Replace emails, card numbers, RRNs, and Korean phone numbers with labels."""
    if text is None:
        return None
    masked = text
    for pattern, replacement in _RULES:
        masked = pattern.sub(replacement, masked)
    return masked

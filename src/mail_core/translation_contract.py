"""Single source of truth for the email-body translation pipeline contract (t110).

Both environment config and DB-backed public settings validate against these
limits, the service exposes them to the SPA, and the frontend batches requests
with the same code-point accounting.
"""

from __future__ import annotations

import math
import re

TARGET_LANG = "zh-CN"
MAX_TRANSLATION_SEGMENTS = 500
MIN_TRANSLATION_MAX_CHARS = 1
MAX_TRANSLATION_MAX_CHARS = 2_000_000
MIN_TRANSLATION_TIMEOUT_S = 1.0
MAX_TRANSLATION_TIMEOUT_S = 600.0

# C0/C1 controls are rejected; tab, newline and carriage return are ordinary
# visible-text whitespace and travel verbatim.
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def unicode_length(text: str) -> int:
    """Count Unicode code points, matching JavaScript Array.from().length."""
    return len(text)


def is_blank_segment(text: str) -> bool:
    """A segment that carries no visible text; returned as an identity item."""
    return not text.strip()


def control_characters_present(text: str) -> bool:
    """True when the segment contains a forbidden C0/C1 control character."""
    return _CONTROL_RE.search(text) is not None


def parse_translation_max_chars(value: object) -> int | None:
    try:
        chars = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if chars < MIN_TRANSLATION_MAX_CHARS or chars > MAX_TRANSLATION_MAX_CHARS:
        return None
    return chars


def parse_translation_timeout_s(value: object) -> float | None:
    try:
        seconds = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if (
        not math.isfinite(seconds)
        or seconds < MIN_TRANSLATION_TIMEOUT_S
        or seconds > MAX_TRANSLATION_TIMEOUT_S
    ):
        return None
    return seconds

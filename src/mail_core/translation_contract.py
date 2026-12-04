"""Single source of truth for the email-body translation pipeline contract (t110)."""
from __future__ import annotations
import math
import re
TARGET_LANG = 'zh-CN'
MAX_TRANSLATION_SEGMENTS = 500
MIN_TRANSLATION_MAX_CHARS = 1
MAX_TRANSLATION_MAX_CHARS = 2000000
MIN_TRANSLATION_TIMEOUT_S = 1.0
MAX_TRANSLATION_TIMEOUT_S = 600.0
_CONTROL_RE = re.compile('[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x7f-\\x9f]')

def unicode_length(text: str) -> int:
    return len(text)

def is_blank_segment(text: str) -> bool:
    return not text.strip()

def control_characters_present(text: str) -> bool:
    return _CONTROL_RE.search(text) is not None

def parse_translation_max_chars(value: object) -> int | None:
    try:
        chars = int(value)
    except (TypeError, ValueError):
        return None
    if chars < MIN_TRANSLATION_MAX_CHARS or chars > MAX_TRANSLATION_MAX_CHARS:
        return None
    return chars

def parse_translation_timeout_s(value: object) -> float | None:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(seconds) or seconds < MIN_TRANSLATION_TIMEOUT_S or seconds > MAX_TRANSLATION_TIMEOUT_S:
        return None
    return seconds

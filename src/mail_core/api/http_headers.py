"Safe HTTP header helpers for mail-core responses."

from __future__ import annotations
import re
from pathlib import PurePosixPath
from urllib.parse import quote

_BAD = re.compile('[\\x00-\\x1f\\x7f"\\\\/;:]')


def content_disposition_attachment(filename: str | None) -> str:
    raw = (filename or "attachment").strip() or "attachment"
    base = PurePosixPath(raw.replace("\\", "/")).name.strip() or "attachment"
    base_clean = re.sub("[\\x00-\\x1f\\x7f]", "", base) or "attachment"
    ascii_candidate = base_clean.encode("ascii", "replace").decode("ascii")
    ascii_name = (
        re.sub('[\\x00-\\x1f\\x7f"\\\\/;:?]', "_", ascii_candidate)[:180].strip()
        or "attachment"
    )
    encoded = quote(base_clean, safe="")
    return f"""attachment; filename="{ascii_name}"; filename*=UTF-8''{encoded}"""

"""Narrow, authenticated browser display types for ordinary files."""
import codecs
from io import BytesIO
import re
from pathlib import Path

from mail_core.blobs.access import is_valid_image_magic

_TYPES = {
    ".pdf": "application/pdf", ".txt": "text/plain", ".png": "image/png",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
}


def preview_type(name, declared, data):
    return verified_type(name, declared, BytesIO(data), False)


def verified_type(name, declared, file, inline):
    if inline:
        return None
    data = file.read(64 * 1024)
    kind = _TYPES.get(Path(name).suffix.lower())
    if not data or not kind or kind != (declared or "").lower():
        return None
    if kind == "application/pdf":
        return kind if re.match(br"%PDF-[12]\.\d[\r\n ]", data) else None
    if kind == "text/plain":
        decoder = codecs.getincrementaldecoder("utf-8-sig")()
        try:
            while data:
                text = decoder.decode(data)
                if re.search(r"[\x00-\x08\x0b\x0e-\x1f]|<", text):
                    return None
                data = file.read(64 * 1024)
            decoder.decode(b"", final=True)
        except UnicodeDecodeError:
            return None
        return kind
    return kind if is_valid_image_magic(data, kind) else None

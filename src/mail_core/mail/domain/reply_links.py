"""Small local projection of unambiguous RFC reply headers."""
import re
from email.parser import BytesHeaderParser

_ID = re.compile(r'<[^<>\s@\x00-\x1f]+@[^<>\s@\x00-\x1f]+>')


def relation(raw, fallback):
    if not _ID.fullmatch(fallback or ''):
        fallback = None
    try:
        header = raw[:262144]
        if len(header) == 262144 and not re.search(br'\r?\n\r?\n', header):
            return [None, None]
        parsed = BytesHeaderParser().parsebytes(header)
        ids, parents, refs = [
            [str(x).strip() for x in parsed.get_all(key, [])]
            for key in ('Message-ID', 'In-Reply-To', 'References')
        ]
        if ids and (len(ids) != 1 or not _ID.fullmatch(ids[0]) or fallback and fallback != ids[0]):
            return [None, None]
        own = ids[0] if ids else fallback
        if len(parents) > 1 or len(refs) > 1 or parents and not _ID.fullmatch(parents[0]):
            return [own, None]
        parent = parents[0] if parents else None
        if refs:
            values = refs[0].split()
            if not values or not all(_ID.fullmatch(v) for v in values) or parent and values[-1] != parent:
                return [own, None]
            parent = values[-1]
        return [own, parent]
    except (ValueError, IndexError, TypeError, UnicodeError):
        return [None, None]

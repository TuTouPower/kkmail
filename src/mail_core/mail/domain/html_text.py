"""Single authoritative HTML-to-plain-text extraction (t0243).

Merged from the two former copies in blobs/archive.py and
mail/application/queries.py. Hidden subtrees (head/script/style) are dropped;
block boundaries collapse to single spaces.
"""

from __future__ import annotations

from html.parser import HTMLParser


class _PlainTextExtractor(HTMLParser):
    def __init__(self, preserve_lines: bool = False) -> None:
        self.preserve_lines = preserve_lines
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"head", "script", "style"}:
            self._hidden.append(tag)
        elif not self._hidden:
            self.parts.append("\n" if self.preserve_lines and tag in {"div","p","br","tr","li","section","hr"} else " ")

    def handle_endtag(self, tag: str) -> None:
        if self._hidden and self._hidden[-1] == tag:
            self._hidden.pop()
        elif not self._hidden:
            self.parts.append("\n" if self.preserve_lines and tag in {"div","p","br","tr","li","section","hr"} else " ")

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(data)


def html_to_text(html: str, *, preserve_lines: bool = False) -> str:
    parser = _PlainTextExtractor(preserve_lines)
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        return ""
    text = "".join(parser.parts)
    return text if preserve_lines else " ".join(text.split())

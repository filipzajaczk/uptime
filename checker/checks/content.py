"""Kontrola treści strony (F3, rodzaj `content`): hash widocznego tekstu i podgląd różnic.

Porównujemy widoczny tekst, a nie surowy HTML: zmiana kolejności atrybutów, skryptów
czy stylów nie jest zmianą treści dla analityka, a podmiana tekstu strony już tak.
Różnice dla człowieka liczy backend z pola `text` (docs/api.md).
"""

from __future__ import annotations

import ssl
from html.parser import HTMLParser

from checker.availability import DEFAULT_TIMEOUT
from checker.checks._http import MAX_BODY_BYTES, fetch, fetch_failure, status_failure
from checker.snapshots import Snapshot, SnapshotKind

MAX_TEXT_CHARS = 100_000
# Zawartość tych znaczników nie jest widoczna na stronie.
HIDDEN_TAGS = frozenset({"script", "style", "noscript", "template", "head"})
# Znaczniki blokowe rozdzielają słowa, np. <p>a</p><p>b</p> to „a b”, a nie „ab”.
BLOCK_TAGS = frozenset(
    {
        "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt", "fieldset",
        "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header",
        "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table", "td", "th", "tr", "ul",
    }
)


class _VisibleText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden_depth = 0
        self.title: str | None = None
        self._in_title = False

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "title":
            self._in_title = True
        if tag in HIDDEN_TAGS:
            self._hidden_depth += 1
        elif tag in BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag in HIDDEN_TAGS and self._hidden_depth:
            self._hidden_depth -= 1
        elif tag in BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title = (self.title or "") + data
        if not self._hidden_depth:
            self.parts.append(data)


def normalize(text: str) -> str:
    """Ciągi białych znaków zamienione na jedną spację, bez spacji na końcach."""
    return " ".join(text.split())


def visible_text(html: str) -> str:
    """Widoczny tekst strony: tytuł i treść <body>, bez skryptów, stylów i komentarzy."""
    parser = _VisibleText()
    parser.feed(html)
    parser.close()
    body = normalize("".join(parser.parts))
    title = normalize(parser.title or "")
    return f"{title} {body}".strip() if title and not body.startswith(title) else body


def content_data(status_code: int, body: bytes, encoding: str, content_type: str) -> dict:
    """Pole `data` migawki `content` (docs/api.md)."""
    raw = body.decode(encoding, errors="replace")
    is_html = content_type in ("text/html", "application/xhtml+xml") or (
        not content_type and "<html" in raw[:2000].lower()
    )
    text = visible_text(raw) if is_html else normalize(raw)
    return {
        "status_code": status_code,
        "length": len(body),
        "text": text[:MAX_TEXT_CHARS],
        # Ucięty tekst albo strona dłuższa niż limit pobierania.
        "truncated": len(text) > MAX_TEXT_CHARS or len(body) >= MAX_BODY_BYTES,
    }


def check_content(url: str, timeout: float = DEFAULT_TIMEOUT, verify: bool | ssl.SSLContext = True) -> Snapshot:
    try:
        page = fetch(url, timeout, verify=verify)
    except Exception as exc:
        return fetch_failure(SnapshotKind.CONTENT, exc)
    failure = status_failure(SnapshotKind.CONTENT, page)
    if failure is not None:
        return failure
    data = content_data(page.status_code, page.body, page.encoding, page.content_type)
    return Snapshot(SnapshotKind.CONTENT, ok=True, data=data)

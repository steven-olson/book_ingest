"""Render a `ParsedDocument`'s per-page LayoutBoxes into our typed
`ExtractedDocument` (markdown text + structural heading info).

Replaces pymupdf4llm's `ParsedDocument.to_markdown(...)`. We render
boxes ourselves so we can:

  - skip page-header / page-footer (downstream doesn't want them)
  - skip pictures and formulas (we don't use the placeholder text)
  - join spans without `get_styled_text`'s per-span strip-and-rejoin
    (which produced the mid-word stray spaces our cleaner had to fix)
  - resolve line-break hyphens aggressively (no style guard)
  - emit no inline `**bold**` / `_italic_` markers (downstream
    consumers don't use them and they hurt fuzzy matching)

Tables reuse `box.table["markdown"]` which the parser computed via
pymupdf4llm's `table_to_markdown`. Re-rendering tables ourselves
would add work for no quality gain.
"""

from __future__ import annotations

from pymupdf4llm.helpers.utils import startswith_bullet

from src.ingest.models import (
    ExtractedDocument,
    ExtractedPage,
    LayoutBox,
    PageHeading,
    PageLayout,
    ParsedDocument,
    TocEntry,
)
from src.misc import timer

_HEADING_LEVELS = {"title": 1, "section-header": 2}
_SKIP_BOXCLASSES = {"page-header", "page-footer", "picture", "formula"}


@timer
def render_document(parsed: ParsedDocument) -> ExtractedDocument:
    return ExtractedDocument(
        page_count=parsed.page_count,
        embedded_toc=[
            TocEntry(level=lvl, title=title, page=page)
            for lvl, title, page in parsed.toc
        ],
        metadata=dict(parsed.metadata),
        pages=[_render_page(page) for page in parsed.pages],
    )


def _render_page(layout: PageLayout) -> ExtractedPage:
    parts: list[str] = []
    headings: list[PageHeading] = []
    for box in layout.boxes:
        if box.boxclass in _SKIP_BOXCLASSES:
            continue
        block = _render_box(box, headings)
        if block:
            parts.append(block)
    return ExtractedPage(
        page_number=layout.page_number,
        markdown="".join(parts),
        headings=headings,
    )


def _render_box(box: LayoutBox, headings: list[PageHeading]) -> str:
    if box.boxclass == "table":
        if box.table and box.table.get("markdown"):
            return box.table["markdown"] + "\n\n"
        return ""

    text = _box_text(box)
    if not text:
        return ""

    if box.boxclass in _HEADING_LEVELS:
        level = _HEADING_LEVELS[box.boxclass]
        headings.append(PageHeading(level=level, text=text))
        return f"{'#' * level} {text}\n\n"
    if box.boxclass == "list-item":
        # Strip an existing bullet glyph (•, ◦, custom PUA chars) so we
        # don't emit "- • foo" when the source PDF already has a bullet.
        if text and startswith_bullet(text):
            text = text[1:].lstrip()
        return f"- {text}\n"
    if box.boxclass == "footnote":
        return f"> {text}\n\n"
    # text, table-fallback, anything else
    return f"{text}\n\n"


def _box_text(box: LayoutBox) -> str:
    """Plain text from a box's textlines — no inline styling.

    Span concatenation: insert a space between spans only when neither
    side already carries whitespace at the boundary. PDF span splits
    are usually at word boundaries (style runs), so we need a separator
    most of the time; the no-space case handles mid-word style breaks
    (where the PDF stored the styled fragments adjacent without any
    whitespace).

    Line joins: single space between lines, with one exception — a
    line ending in `-` followed by a line starting with a letter is
    treated as cross-line hyphenation and joined without the hyphen
    or any space.
    """
    if not box.textlines:
        return ""
    line_texts: list[str] = []
    for line in box.textlines:
        line_text = _join_spans(line.get("spans", [])).rstrip()
        if line_text:
            line_texts.append(line_text)
    if not line_texts:
        return ""

    out = line_texts[0]
    for nxt in line_texts[1:]:
        nxt_l = nxt.lstrip()
        if not nxt_l:
            continue
        if out.endswith("-") and nxt_l[0].isalpha():
            out = out[:-1] + nxt_l
        else:
            out = out + " " + nxt_l
    return out.strip()


def _join_spans(spans) -> str:
    out = ""
    for span in spans:
        text = span.get("text", "")
        if not text:
            continue
        if out and not out[-1].isspace() and not text[0].isspace():
            out += " "
        out += text
    return out

"""Stage 1 of ingest: PDF on disk → `ExtractedDocument`.

Two halves, both bundled into private helper classes:

  - `_PdfParser` runs pymupdf4llm's `parse_document` (with OCR /
    images / progress disabled) and adapts the result into our typed
    `ParsedDocument`, so upstream pymupdf4llm types don't appear in
    our shapes.
  - `_MarkdownRenderer` walks the layout boxes per page and produces
    `ExtractedDocument` (markdown text + structural heading info).

Entry point: `MarkdownExtractor(path).extract() -> ExtractedDocument`.
"""

from __future__ import annotations

from pathlib import Path

from pymupdf4llm.helpers import document_layout as _pml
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


class MarkdownExtractor:
    """PDF on disk → `ExtractedDocument` (per-page markdown + headings)."""

    def __init__(self, file_path: str | Path):
        self.file_path = Path(file_path)

    def extract(self) -> ExtractedDocument:
        parsed = _PdfParser.parse(self.file_path)
        return _MarkdownRenderer.render(parsed)


class _PdfParser:
    """pymupdf4llm `parse_document` adapter into our `ParsedDocument`.

    All methods are static — there's no per-document state worth
    holding. The class exists as a namespace for the parsing +
    type-mapping operations that belong together.

    Settings disabled: OCR (no backend installed), image embedding /
    writing (we don't extract images), `force_text` on pictures (we
    skip them in rendering), and the progress bar (Textual UI handles
    user-facing progress).
    """

    @staticmethod
    @timer
    def parse(file_path: Path) -> ParsedDocument:
        parsed = _pml.parse_document(
            str(file_path),
            use_ocr=False,
            embed_images=False,
            write_images=False,
            force_text=False,
            show_progress=False,
        )
        return _PdfParser._adapt_document(parsed)

    @staticmethod
    def _adapt_document(parsed: _pml.ParsedDocument) -> ParsedDocument:
        return ParsedDocument(
            page_count=parsed.page_count,
            toc=list(parsed.toc or []),
            metadata=dict(parsed.metadata or {}),
            pages=tuple(_PdfParser._adapt_page(p) for p in parsed.pages),
        )

    @staticmethod
    def _adapt_page(page: _pml.PageLayout) -> PageLayout:
        return PageLayout(
            page_number=page.page_number,
            width=page.width,
            height=page.height,
            boxes=tuple(_PdfParser._adapt_box(b) for b in page.boxes),
        )

    @staticmethod
    def _adapt_box(box: _pml.LayoutBox) -> LayoutBox:
        return LayoutBox(
            x0=box.x0,
            y0=box.y0,
            x1=box.x1,
            y1=box.y1,
            boxclass=box.boxclass,
            textlines=tuple(box.textlines or ()),
            table=box.table,
        )


class _MarkdownRenderer:
    """Render `ParsedDocument` boxes into `ExtractedDocument` markdown.

    All methods are static / classmethod — no per-document state. The
    class exists as a namespace for the rendering operations and the
    constants that drive them.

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

    HEADING_LEVELS = {"title": 1, "section-header": 2}
    SKIP_BOXCLASSES = {"page-header", "page-footer", "picture", "formula"}

    @classmethod
    @timer
    def render(cls, parsed: ParsedDocument) -> ExtractedDocument:
        return ExtractedDocument(
            page_count=parsed.page_count,
            embedded_toc=[
                TocEntry(level=lvl, title=title, page=page)
                for lvl, title, page in parsed.toc
            ],
            metadata=dict(parsed.metadata),
            pages=[cls._render_page(page) for page in parsed.pages],
        )

    @classmethod
    def _render_page(cls, layout: PageLayout) -> ExtractedPage:
        parts: list[str] = []
        headings: list[PageHeading] = []
        for box in layout.boxes:
            if box.boxclass in cls.SKIP_BOXCLASSES:
                continue
            block = cls._render_box(box, headings)
            if block:
                parts.append(block)
        return ExtractedPage(
            page_number=layout.page_number,
            markdown="".join(parts),
            headings=headings,
        )

    @classmethod
    def _render_box(cls, box: LayoutBox, headings: list[PageHeading]) -> str:
        if box.boxclass == "table":
            if box.table and box.table.get("markdown"):
                return box.table["markdown"] + "\n\n"
            return ""

        text = cls._box_text(box)
        if not text:
            return ""

        if box.boxclass in cls.HEADING_LEVELS:
            level = cls.HEADING_LEVELS[box.boxclass]
            headings.append(PageHeading(level=level, text=text))
            return f"{'#' * level} {text}\n\n"
        if box.boxclass == "list-item":
            # Strip an existing bullet glyph (•, ◦, custom PUA chars)
            # so we don't emit "- • foo" when the source PDF already
            # has a bullet.
            if startswith_bullet(text):
                text = text[1:].lstrip()
            return f"- {text}\n"
        if box.boxclass == "footnote":
            return f"> {text}\n\n"
        # text, table-fallback, anything else
        return f"{text}\n\n"

    @staticmethod
    def _box_text(box: LayoutBox) -> str:
        """Plain text from a box's textlines — no inline styling.

        Span concatenation: insert a space between spans only when
        neither side already carries whitespace at the boundary. PDF
        span splits are usually at word boundaries (style runs), so we
        need a separator most of the time; the no-space case handles
        mid-word style breaks (where the PDF stored the styled
        fragments adjacent without any whitespace).

        Line joins: single space between lines, with one exception —
        a line ending in `-` followed by a line starting with a letter
        is treated as cross-line hyphenation and joined without the
        hyphen or any space.
        """
        if not box.textlines:
            return ""
        line_texts: list[str] = []
        for line in box.textlines:
            line_text = _MarkdownRenderer._join_spans(line.get("spans", [])).rstrip()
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

    @staticmethod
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

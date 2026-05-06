"""Adapter around pymupdf4llm's `parse_document`.

We delegate the per-page parsing loop entirely to
`pymupdf4llm.helpers.document_layout.parse_document` with the features
we don't want disabled (OCR, image embedding, progress bars). The
pymupdf4llm result is mapped into our own `ParsedDocument` /
`PageLayout` / `LayoutBox` (`src.ingest.models.extraction`) so
upstream types don't appear in this package's public shape.

Things we explicitly opt out of via `parse_document` parameters:

  - `use_ocr=False`          : no OCR analysis, no OCR backend
  - `embed_images=False`     : no image bytes attached to picture boxes
  - `write_images=False`     : no image files written to disk
  - `force_text=False`       : pictures/formulas get no textlines
  - `show_progress=False`    : Textual UI handles user-facing progress
"""

from __future__ import annotations

from pathlib import Path

from pymupdf4llm.helpers import document_layout as _pml

from src.ingest.models import LayoutBox, PageLayout, ParsedDocument
from src.misc import timer


class PdfParser:
    """Parse a PDF into a `ParsedDocument` of typed layout boxes."""

    def __init__(self, file_path: str | Path):
        self.file_path = Path(file_path)

    @timer
    def parse(self) -> ParsedDocument:
        parsed = _pml.parse_document(
            str(self.file_path),
            use_ocr=False,
            embed_images=False,
            write_images=False,
            force_text=False,
            show_progress=False,
        )
        return _adapt_document(parsed)


def _adapt_document(parsed: _pml.ParsedDocument) -> ParsedDocument:
    return ParsedDocument(
        page_count=parsed.page_count,
        toc=list(parsed.toc or []),
        metadata=dict(parsed.metadata or {}),
        pages=tuple(_adapt_page(p) for p in parsed.pages),
    )


def _adapt_page(page: _pml.PageLayout) -> PageLayout:
    return PageLayout(
        page_number=page.page_number,
        width=page.width,
        height=page.height,
        boxes=tuple(_adapt_box(b) for b in page.boxes),
    )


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

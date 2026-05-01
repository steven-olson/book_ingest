"""PdfParser — orchestrate per-page parsing of a PDF.

Replaces pymupdf4llm's `parse_document` with a focused class that
follows the same orchestrator pattern as `PdfIngestor`. The genuinely
hard work (reading order, table structure recognition, text-line
extraction) stays in `pymupdf4llm.helpers.utils` / `helpers.get_text_lines`
— we call those utilities as black boxes. What we own is the order
things happen in and which branches we include.

What we drop relative to `parse_document`:

  - OCR backend selection and per-page OCR decision (no OCR backends
    installed; this code path is dead for us).
  - Image embedding / writing, force_text branch (we don't extract
    images; downstream renderer skips picture/formula boxes).
  - Page-filter kwargs and validation (we always parse every page).
  - Progress bars and INFO_MESSAGES gathering (Textual UI handles
    user-facing progress; logging handles the rest).

The output is our own `ParsedDocument` / `PageLayout` / `LayoutBox`
(`src.ingest.models.extraction`) — pymupdf4llm types don't appear
in the public shape.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pymupdf
from pymupdf.mupdf import pdf_dict_del, pdf_dict_get, pdf_trailer
from pymupdf4llm.helpers import utils
from pymupdf4llm.helpers.document_layout import LayoutBox as _PymupdfLayoutBox
from pymupdf4llm.helpers.get_text_lines import get_raw_lines

from src.ingest.models import LayoutBox, PageLayout, ParsedDocument
from src.misc import timer

log = logging.getLogger(__name__)

# Same flags pymupdf4llm uses for its primary text extraction. Kept in
# sync so our textline output matches what its utilities expect.
_TEXT_FLAGS = (
    pymupdf.TEXT_COLLECT_STYLES
    | pymupdf.TEXT_COLLECT_VECTORS
    | pymupdf.TEXT_PRESERVE_IMAGES
    | pymupdf.TEXT_ACCURATE_BBOXES
    | pymupdf.TEXT_MEDIABOX_CLIP
    | pymupdf.TEXT_IGNORE_ACTUALTEXT
)


class PdfParser:
    """Parse a PDF into a ParsedDocument: per-page layout boxes,
    classified by MuPDF's layout model with reading order resolved
    and tables extracted."""

    def __init__(self, file_path: str | Path):
        self.file_path = Path(file_path)

    @timer
    def parse(self) -> ParsedDocument:
        with pymupdf.open(self.file_path) as doc:
            self._strip_struct_tree(doc)
            return ParsedDocument(
                page_count=doc.page_count,
                toc=doc.get_toc(simple=True),
                pages=tuple(
                    self._parse_page(doc.load_page(pno))
                    for pno in range(doc.page_count)
                ),
            )

    @staticmethod
    def _strip_struct_tree(doc: pymupdf.Document) -> None:
        """Remove the PDF accessibility tree. We don't use it and leaving
        it in can degrade pymupdf performance on large books."""
        if not doc.is_pdf:
            return
        mypdf = pymupdf._as_pdf_document(doc)
        root = pdf_dict_get(pdf_trailer(mypdf), pymupdf.PDF_NAME("Root"))
        pdf_dict_del(root, pymupdf.PDF_NAME("StructTreeRoot"))

    def _parse_page(self, page: pymupdf.Page) -> PageLayout:
        """Per-page orchestrator: blocks → layout → reading order →
        tables → typed boxes."""
        page.remove_rotation()
        textpage, blocks, fulltext = self._extract_blocks(page)
        layout_info = self._classify_layout(page, blocks)
        tables, table_blocks = self._detect_tables(
            page, layout_info, textpage
        )
        boxes = tuple(
            self._build_box(box_info, fulltext, table_blocks, tables)
            for box_info in layout_info
        )
        return PageLayout(
            page_number=page.number + 1,
            width=page.rect.width,
            height=page.rect.height,
            boxes=boxes,
        )

    @staticmethod
    def _extract_blocks(page: pymupdf.Page):
        """Extract text once. Returns (textpage, all blocks,
        text-only blocks)."""
        textpage = page.get_textpage(
            flags=_TEXT_FLAGS, clip=pymupdf.INFINITE_RECT()
        )
        blocks = textpage.extractDICT()["blocks"]
        fulltext = [b for b in blocks if b["type"] == 0]
        return textpage, blocks, fulltext

    @staticmethod
    def _classify_layout(page: pymupdf.Page, blocks: list) -> list:
        """Run MuPDF layout analysis, clean up known classification
        quirks, then resolve reading order. Returns the reordered
        layout-info list. Each entry is a tuple
        `(x0, y0, x1, y1, boxclass)`."""
        page.get_layout()
        utils.clean_pictures(page, blocks)
        utils.add_image_orphans(page, blocks)
        if any(b[4] == "table" for b in page.layout_information):
            utils.clean_tables(page, blocks)
        return utils.find_reading_order(
            page.rect, blocks, page.layout_information
        )

    @staticmethod
    def _detect_tables(page: pymupdf.Page, layout_info: list, textpage):
        """Find tables on the page and prepare the character-level
        blocks the cell-extraction utilities need. Returns
        `(TableFinder | None, table_blocks | None)`."""
        if not any(b[4] == "table" for b in layout_info):
            return None, None
        all_lines, all_boxes = utils.complete_table_structure(page)
        tables = page.find_tables(
            strategy="lines_strict", add_lines=all_lines, add_boxes=all_boxes
        )
        # extractRAWDICT is character-level; needed for accurate cell
        # extraction. We never OCR, so this branch is always taken.
        table_blocks = [
            b for b in textpage.extractRAWDICT()["blocks"] if b["type"] == 0
        ]
        return tables, table_blocks

    def _build_box(
        self, box_info, fulltext, table_blocks, tables
    ) -> LayoutBox:
        """Turn one MuPDF layout-info tuple into a typed LayoutBox
        with the per-class data attached."""
        x0, y0, x1, y1, boxclass = box_info
        clip = pymupdf.Rect(x0, y0, x1, y1)

        if boxclass in ("picture", "formula"):
            # Skipped during rendering — no need to extract textlines.
            return LayoutBox(
                x0=x0, y0=y0, x1=x1, y1=y1, boxclass=boxclass
            )

        if boxclass == "table":
            table = self._build_table(tables, table_blocks, x0, y0, x1, y1)
            if table is not None:
                return LayoutBox(
                    x0=x0, y0=y0, x1=x1, y1=y1,
                    boxclass="table", table=table,
                )
            # Table structure detection failed — fall through and
            # extract textlines so the renderer can render as text.
            boxclass = "table-fallback"

        textlines = tuple(
            {"bbox": l[0], "spans": l[1]}
            for l in get_raw_lines(textpage=None, blocks=fulltext, clip=clip)
        )
        return LayoutBox(
            x0=x0, y0=y0, x1=x1, y1=y1,
            boxclass=boxclass, textlines=textlines,
        )

    @staticmethod
    def _build_table(
        tables, table_blocks, x0: float, y0: float, x1: float, y1: float
    ) -> dict | None:
        """Extract a table's cells + markdown for a layout-info table
        box. Returns None when structure recognition fails for this
        box (the caller falls back to text extraction).

        We construct a pymupdf4llm `LayoutBox` to hand to the cell
        utilities — they read `.x0/.y0/.x1/.y1/.table` off it. Our
        own `LayoutBox` is frozen, so we use theirs as a scratch
        container, then return only the populated table dict.
        """
        clip = pymupdf.Rect(x0, y0, x1, y1)
        try:
            table = next(
                tab
                for tab in tables.tables
                if pymupdf.table._iou(tab.bbox, clip) > 0.6
            )
        except (StopIteration, AttributeError):
            return None

        cells = [[c for c in row.cells] for row in table.rows]
        row_count = table.row_count
        if table.header.external:
            cells.insert(0, table.header.cells)
            row_count += 1

        scratch = _PymupdfLayoutBox(
            x0=x0, y0=y0, x1=x1, y1=y1, boxclass="table"
        )
        scratch.table = {
            "bbox": list(table.bbox),
            "row_count": row_count,
            "col_count": table.col_count,
            "cells": cells,
        }
        scratch.table["extract"] = utils.table_extract(
            table_blocks, scratch, ocrpage=False
        )
        scratch.table["markdown"] = utils.table_to_markdown(
            table_blocks, scratch, ocrpage=False, markdown=True
        )
        return scratch.table

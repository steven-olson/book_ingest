"""Typed data shapes for the markdown extraction and cleaning stages.

Three regimes in this file:

  - The parser's intermediate output (`ParsedDocument`, `PageLayout`,
    `LayoutBox`) — frozen dataclasses, pymupdf4llm types kept out of
    the public shape so the renderer reads from these directly.
  - The renderer's final output (`PageHeading`, `ExtractedPage`,
    `ExtractedDocument`) — pydantic models, since the ingest pipeline
    treats these as a stable cross-module data contract.
  - The cleaner's output (`CleanedPageMarkdown`) — a lightweight
    page-level markdown container, structurally a sibling to
    `ExtractedDocument`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from src.ingest.models.toc import TocEntry


@dataclass(frozen=True)
class LayoutBox:
    """One layout-detected region on a page.

    `boxclass` is one of the strings MuPDF's layout model emits:
    title, section-header, text, list-item, footnote, page-header,
    page-footer, picture, formula, table, table-fallback.

    `textlines` is populated for text-bearing classes; each element is
    a `{"bbox": (x0,y0,x1,y1), "spans": [span_dict, ...]}` dict — the
    same shape `pymupdf4llm.helpers.get_text_lines.get_raw_lines`
    returns. `table` is populated for tables and carries the cell
    matrix plus a pre-rendered markdown string.
    """

    x0: float
    y0: float
    x1: float
    y1: float
    boxclass: str
    textlines: tuple[dict, ...] = ()
    table: dict | None = None


@dataclass(frozen=True)
class PageLayout:
    """Per-page layout result."""

    page_number: int  # 1-indexed (matches pymupdf4llm's convention)
    width: float
    height: float
    boxes: tuple[LayoutBox, ...]


@dataclass(frozen=True)
class ParsedDocument:
    """Whole-document parse result."""

    page_count: int
    toc: list[Any] = field(default_factory=list)  # pymupdf get_toc(simple=True) shape
    metadata: dict = field(default_factory=dict)  # pymupdf Document.metadata
    pages: tuple[PageLayout, ...] = ()


# --- Renderer output: the data shape the ingest pipeline consumes ---


class PageHeading(BaseModel):
    """A heading-class box detected on a page by the layout pipeline.

    `level` mirrors the pymupdf4llm box class: 1 for `title`, 2 for
    `section-header`. `text` is the plain text of the heading, with
    inline styling stripped.
    """

    level: int
    text: str


class ExtractedPage(BaseModel):
    """One page's render output: rendered markdown + heading boxes."""

    page_number: int
    markdown: str
    headings: list[PageHeading]


class ExtractedDocument(BaseModel):
    """Whole-document render output. Index `i` of `pages` is page `i`.

    Carries enough document-level context that downstream stages don't
    need to re-open the PDF: `page_count` for range math,
    `embedded_toc` for TOC source selection, and `metadata` for
    Book-level fields (title, author, etc.).
    """

    page_count: int
    embedded_toc: list[TocEntry] = Field(default_factory=list)
    metadata: dict = Field(default_factory=dict)
    pages: list[ExtractedPage] = Field(default_factory=list)


# --- Cleaning-stage output ---


class CleanedPageMarkdown(BaseModel):
    """Per-page markdown after artifact cleanup. Index `i` is page `i`."""

    pages: list[str]

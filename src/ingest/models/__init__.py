"""Pydantic models (and a few internal frozen dataclasses) for the
ingest pipeline.

Files are split by stage:

  - _base.py           : id helpers (Id), shared PagedEntity base
  - extraction.py      : parser output (ParsedDocument, PageLayout,
                         LayoutBox), renderer output (PageHeading,
                         ExtractedPage, ExtractedDocument), and the
                         cleaner's output (CleanedPageMarkdown)
  - toc.py             : TocEntry, TocNode
  - container_page.py  : ContainerPage and its Paragraph
  - container.py       : Container
  - book.py            : Book

The data hierarchy reads top-down through these files:
Book → Container → ContainerPage → Paragraph.
"""

from src.ingest.models._base import Id, PagedEntity
from src.ingest.models.book import Book
from src.ingest.models.container import Container
from src.ingest.models.container_page import ContainerPage, Paragraph
from src.ingest.models.extraction import (
    CleanedPageMarkdown,
    ExtractedDocument,
    ExtractedPage,
    LayoutBox,
    PageHeading,
    PageLayout,
    ParsedDocument,
)
from src.ingest.models.toc import TocEntry, TocNode

__all__ = [
    "Book",
    "CleanedPageMarkdown",
    "Container",
    "ContainerPage",
    "ExtractedDocument",
    "ExtractedPage",
    "Id",
    "LayoutBox",
    "PageHeading",
    "PageLayout",
    "PagedEntity",
    "Paragraph",
    "ParsedDocument",
    "TocEntry",
    "TocNode",
]

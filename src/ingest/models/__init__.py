"""Pydantic models (and a few internal frozen dataclasses) for the
ingest pipeline.

Files are split by stage:

  - _base.py           : id helpers, shared PagedEntity base
  - extraction.py      : PdfParser output (ParsedDocument, PageLayout,
                         LayoutBox) and renderer output (PageHeading,
                         ExtractedPage, ExtractedDocument)
  - pages.py           : CleanedPageMarkdown
  - toc.py             : TocEntry, TocNode
  - paragraph.py       : Paragraph
  - container_page.py  : ContainerPage
  - container.py       : Container
  - book.py            : Book

The data hierarchy reads top-down through these files:
Book → Container → ContainerPage → Paragraph.
"""

from src.ingest.models._base import PagedEntity, book_seed_id, hash_id, new_id
from src.ingest.models.book import Book
from src.ingest.models.container import Container
from src.ingest.models.container_page import ContainerPage
from src.ingest.models.extraction import (
    ExtractedDocument,
    ExtractedPage,
    LayoutBox,
    PageHeading,
    PageLayout,
    ParsedDocument,
)
from src.ingest.models.pages import CleanedPageMarkdown
from src.ingest.models.paragraph import Paragraph
from src.ingest.models.toc import TocEntry, TocNode

__all__ = [
    "Book",
    "CleanedPageMarkdown",
    "Container",
    "ContainerPage",
    "ExtractedDocument",
    "ExtractedPage",
    "LayoutBox",
    "PageHeading",
    "PageLayout",
    "PagedEntity",
    "Paragraph",
    "ParsedDocument",
    "TocEntry",
    "TocNode",
    "book_seed_id",
    "hash_id",
    "new_id",
]

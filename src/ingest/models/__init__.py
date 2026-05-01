"""Pydantic models (and a few internal frozen dataclasses) for the
ingest pipeline.

Files are split by stage:

  - _base.py     : id helpers, shared PagedEntity base
  - extraction.py: PdfParser output (ParsedDocument, PageLayout,
                   LayoutBox) and renderer output (PageHeading,
                   ExtractedPage, ExtractedDocument)
  - pages.py     : CleanedPageMarkdown
  - toc.py       : TocEntry, TocNode
  - container.py : ContainerPage, Container
  - book.py      : Book
"""

from src.ingest.models._base import PagedEntity, hash_id, new_id
from src.ingest.models.book import Book
from src.ingest.models.container import Container, ContainerPage
from src.ingest.models.extraction import (
    ExtractedDocument,
    ExtractedPage,
    LayoutBox,
    PageHeading,
    PageLayout,
    ParsedDocument,
)
from src.ingest.models.pages import CleanedPageMarkdown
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
    "ParsedDocument",
    "TocEntry",
    "TocNode",
    "hash_id",
    "new_id",
]

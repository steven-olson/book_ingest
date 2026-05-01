"""Pydantic models for the ingest pipeline.

Each model corresponds to data that flows between PdfIngestor's helper
methods. Files are split by stage:

  - _base.py     : id helpers, shared PagedEntity base
  - pages.py     : ExtractedDocument, ExtractedPage, PageHeading,
                   CleanedPageMarkdown
  - toc.py       : TocEntry, TocNode
  - container.py : ContainerPage, Container
  - book.py      : Book
"""

from src.ingest.models._base import PagedEntity, hash_id, new_id
from src.ingest.models.book import Book
from src.ingest.models.container import Container, ContainerPage
from src.ingest.models.pages import (
    CleanedPageMarkdown,
    ExtractedDocument,
    ExtractedPage,
    PageHeading,
)
from src.ingest.models.toc import TocEntry, TocNode

__all__ = [
    "Book",
    "CleanedPageMarkdown",
    "Container",
    "ContainerPage",
    "ExtractedDocument",
    "ExtractedPage",
    "PageHeading",
    "PagedEntity",
    "TocEntry",
    "TocNode",
    "hash_id",
    "new_id",
]

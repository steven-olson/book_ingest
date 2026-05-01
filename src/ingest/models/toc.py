"""TOC data: the flat entries picked from a source, and the recursive
tree built from them.

Two stages, two models:

  - `TocEntry` is one row of a flat TOC source — the unit produced by
    pymupdf's embedded TOC and by the printed-Contents extractor. Pages
    here are 1-indexed (the PDF's own convention).
  - `TocNode` is a node in the recursive tree the builder produces.
    Pages here are 0-indexed (matching the rest of the pipeline) and
    end-page ranges have been resolved.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class TocEntry(BaseModel):
    """One flat entry: indent level, title, 1-indexed start page."""

    level: int
    title: str
    page: int


class TocNode(BaseModel):
    """One node in the recursive TOC tree (0-indexed page range)."""

    title: str
    start_page: int
    end_page: int
    children: list["TocNode"] = Field(default_factory=list)

    def is_leaf(self) -> bool:
        return not self.children

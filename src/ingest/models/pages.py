"""Page-level extraction and cleaning models.

Two stages flow through the pipeline:

  - `ExtractedDocument` — output of the extractor. Carries both the
    rendered per-page markdown *and* the structural heading info that
    pymupdf4llm's layout pipeline produced upstream. Heading detection
    works directly off `boxclass` here, no regex over markdown.
  - `CleanedPageMarkdown` — output of the cleaner. Text-only view; the
    cleaner doesn't touch structure (and structure wouldn't change if
    it did).
"""

from __future__ import annotations

from pydantic import BaseModel


class PageHeading(BaseModel):
    """A heading-class box detected on a page by the layout pipeline.

    `level` mirrors the pymupdf4llm box class: 1 for `title`, 2 for
    `section-header`. `text` is the plain text of the heading, with
    inline styling stripped.
    """

    level: int
    text: str


class ExtractedPage(BaseModel):
    """One page's extraction output: rendered markdown + heading boxes."""

    page_number: int
    markdown: str
    headings: list[PageHeading]


class ExtractedDocument(BaseModel):
    """All pages' extraction output. Index `i` is page `i`."""

    pages: list[ExtractedPage]


class CleanedPageMarkdown(BaseModel):
    """Per-page markdown after artifact cleanup. Index `i` is page `i`."""

    pages: list[str]

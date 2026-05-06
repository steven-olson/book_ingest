"""Paragraph — atomic text unit of the data hierarchy.

`Book` → `Container` (recursive, leaves carry paragraphs) → `Paragraph`.

A paragraph lives inside its most-granular (leaf) `Container`. Every
paragraph carries the id of that container so the relationship round-
trips into a relational store as a foreign key. `start_page` /
`end_page` capture the original PDF page span — equal for paragraphs
that fit on one page, distinct when the paragraph crosses a page
boundary in the source PDF.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from src.ingest.models._base import Id


class Paragraph(BaseModel):
    id: str = Field(default_factory=Id.new)
    container_id: str
    text: str
    start_page: int
    end_page: int
    position: int

    def __repr_args__(self):
        yield "id", self.id[:8]
        if self.start_page == self.end_page:
            yield "page", self.start_page + 1
        else:
            yield "pages", f"{self.start_page + 1}-{self.end_page + 1}"
        yield "chars", len(self.text)

"""Container — recursive tree node in the data hierarchy.

`Book` → `Container` (recursive) → `Paragraph`.

A Container mirrors a TOC node, plus optional detector-derived
sub-containers and paragraphs at TOC-leaves. In a fully-built tree a
container is either internal (has `children`) or terminal (carries
`paragraphs`); never both.

Identity / relationships:

  - `id`        — deterministic 32-char hash; stable across re-ingests.
  - `parent_id` — id of the immediately enclosing container, or `None`
                  for top-level containers (their parent is the book).
  - `book_id`   — id of the owning book; same value for every container
                  in a given book's tree.

The skeleton builder produces containers with `children`/`paragraphs`
both empty for TOC-leaves; the assembler then fills exactly one of the
two on every leaf.
"""

from __future__ import annotations

from pydantic import Field

from src.ingest.models._base import PagedEntity
from src.ingest.models.paragraph import Paragraph


class Container(PagedEntity):
    """A node in the Container tree — internal (children) or leaf (paragraphs)."""

    parent_id: str | None = None
    book_id: str
    children: list["Container"] = Field(default_factory=list)
    paragraphs: list[Paragraph] = Field(default_factory=list)

    def is_leaf(self) -> bool:
        return not self.children

    def __repr_args__(self):
        yield from super().__repr_args__()
        if self.children:
            yield "children", len(self.children)
        else:
            yield "paragraphs", len(self.paragraphs)
            yield "markdown_chars", sum(len(p.text) for p in self.paragraphs)

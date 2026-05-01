"""Container tree: the typed structure that the assembly phase builds.

A `Container` mirrors a TOC node, plus optional detector-derived
sub-containers and per-page markdown blocks. In a fully-built tree a
container is either internal (has `children`) or terminal (carries
`pages`); never both.

The skeleton builder produces containers with both fields empty for
TOC-leaves; the leaf expander then fills exactly one of the two on
every leaf.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from src.ingest.models._base import PagedEntity


class ContainerPage(BaseModel):
    """One page's markdown block inside a leaf container."""

    page: int
    markdown: str = ""


class Container(PagedEntity):
    """A node in the Container tree — internal (children) or leaf (pages)."""

    children: list["Container"] = Field(default_factory=list)
    pages: list[ContainerPage] = Field(default_factory=list)

    def is_leaf(self) -> bool:
        return not self.children

    def __repr_args__(self):
        yield from super().__repr_args__()
        if self.children:
            yield "children", len(self.children)
        else:
            yield "page_blocks", len(self.pages)
            yield "markdown_chars", sum(len(p.markdown) for p in self.pages)

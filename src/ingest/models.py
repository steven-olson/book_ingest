"""Data models for the ingest pipeline.

A book is a tree of `Container`s of arbitrary depth — the shape comes
from the PDF's table of contents, with leaf-level subdivisions added by
the in-text heading detector when the TOC is coarse. A container is
either internal (has `children`) or a leaf (carries `pages`); in a
fully-built tree it never has both.

    Book
    └── containers: list[Container]
        └── children: list[Container]   # recursive
            ...
            └── pages: list[ContainerPage]   # leaves only

Each container's id is `hash_id(parent_id, "container", position)` so
re-ingesting the same PDF produces stable ids; top-level containers use
`book_id` as their parent.
"""

from __future__ import annotations

import hashlib
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def new_id() -> str:
    return str(uuid4())


def hash_id(*parts: object) -> str:
    """Deterministic 32-char hex id from joined parts."""
    seed = "|".join(str(p) for p in parts).encode("utf-8")
    return hashlib.sha256(seed).hexdigest()[:32]


class PagedEntity(BaseModel):
    """Shared base for entities that span an inclusive 0-indexed page range."""

    id: str = Field(default_factory=new_id)
    title: str
    start_page: int
    end_page: int

    def __repr_args__(self):
        yield "id", self.id[:8]
        yield "title", self.title
        yield "pages", f"{self.start_page + 1}-{self.end_page + 1}"


class ContainerPage(BaseModel):
    page: int
    markdown: str = ""


class Container(PagedEntity):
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

    def to_item(
        self,
        book_id: str,
        parent_id: str,
        position: int,
        depth: int,
    ) -> dict[str, Any]:
        return {
            "id": self.id,
            "book_id": book_id,
            "parent_id": parent_id,
            "title": self.title,
            "start_page": self.start_page,
            "end_page": self.end_page,
            "position": position,
            "depth": depth,
            "is_leaf": self.is_leaf(),
            "child_count": len(self.children),
            "page_count": len(self.pages),
        }

    def base_page_item(
        self,
        book_id: str,
        parent_id: str,
        position: int,
        depth: int,
    ) -> dict[str, Any]:
        """Item fields for this container's page rows *minus* per-page fields.

        The writer adds chunk_index / page / page_count / markdown when
        fanning a leaf out across one row per page.
        """
        return {
            "container_id": self.id,
            "book_id": book_id,
            "parent_id": parent_id,
            "title": self.title,
            "start_page": self.start_page,
            "end_page": self.end_page,
            "position": position,
            "depth": depth,
        }


class Book(BaseModel):
    id: str = Field(default_factory=new_id)
    title: str
    page_count: int
    containers: list[Container] = Field(default_factory=list)

    def __repr_args__(self):
        yield "id", self.id[:8]
        yield "title", self.title
        yield "pages", self.page_count
        yield "containers", len(self.containers)

    def to_item(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "page_count": self.page_count,
            "container_count": len(self.containers),
        }

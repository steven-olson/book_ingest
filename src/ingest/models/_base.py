"""Shared id helpers and base classes for the ingest models."""

from __future__ import annotations

import hashlib
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, Field


class Id:
    """Namespace for id-generation helpers.

    Three ways to mint an id:

      - `Id.new()`           — random UUID4 (used as Pydantic
                               default factory when no determinism
                               is required).
      - `Id.hash(*parts)`    — deterministic 32-char hex hash of
                               joined parts; used to derive child
                               container ids from parent context.
      - `Id.book_seed(path)` — deterministic book id from a PDF's
                               content hash; re-ingesting the same
                               file produces the same Book.id and
                               thus the same id tree below it.
    """

    @staticmethod
    def new() -> str:
        return str(uuid4())

    @staticmethod
    def hash(*parts: object) -> str:
        seed = "|".join(str(p) for p in parts).encode("utf-8")
        return hashlib.sha256(seed).hexdigest()[:32]

    @staticmethod
    def book_seed(path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        return Id.hash(h.hexdigest(), "book")


class PagedEntity(BaseModel):
    """Shared base for entities that span an inclusive 0-indexed page range."""

    id: str = Field(default_factory=Id.new)
    title: str
    start_page: int
    end_page: int

    def __repr_args__(self):
        yield "id", self.id[:8]
        yield "title", self.title
        yield "pages", f"{self.start_page + 1}-{self.end_page + 1}"

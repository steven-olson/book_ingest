"""Shared id helpers and base classes for the ingest models."""

from __future__ import annotations

import hashlib
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, Field


def new_id() -> str:
    return str(uuid4())


def hash_id(*parts: object) -> str:
    """Deterministic 32-char hex id from joined parts."""
    seed = "|".join(str(p) for p in parts).encode("utf-8")
    return hashlib.sha256(seed).hexdigest()[:32]


def book_seed_id(path: Path) -> str:
    """Deterministic 32-char book id derived from a PDF's content hash.

    Re-ingesting the same file always produces the same `Book.id`,
    which transitively stabilizes every container id below it.
    """
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return hash_id(h.hexdigest(), "book")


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

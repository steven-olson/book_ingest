"""The top-level Book model — final output of the ingest pipeline."""

from __future__ import annotations

from pydantic import BaseModel, Field

from src.ingest.models._base import new_id
from src.ingest.models.container import Container


class Book(BaseModel):
    """A book is a tree of containers plus identifying metadata."""

    id: str = Field(default_factory=new_id)
    title: str
    page_count: int
    containers: list[Container] = Field(default_factory=list)

    def __repr_args__(self):
        yield "id", self.id[:8]
        yield "title", self.title
        yield "pages", self.page_count
        yield "containers", len(self.containers)

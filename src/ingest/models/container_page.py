"""ContainerPage — terminal page-level item in the data hierarchy.

`Book` → `Container` (recursive) → `ContainerPage` → `Paragraph`.

Each ContainerPage represents one physical page's worth of content
inside a leaf Container. The page's markdown has been split into
paragraphs by `ParagraphSplitter`; the `text` property recovers the
joined form (blank-line-separated) for consumers that want a single
blob.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from src.ingest.models.paragraph import Paragraph


class ContainerPage(BaseModel):
    page: int
    paragraphs: list[Paragraph] = Field(default_factory=list)

    @property
    def text(self) -> str:
        """Joined markdown view of this page — blank-line-separated."""
        return "\n\n".join(p.text for p in self.paragraphs)

"""Page-level data: ContainerPage and its constituent Paragraphs.

`Book` → `Container` (recursive) → `ContainerPage` → `Paragraph`.

A `ContainerPage` represents one physical page's worth of content
inside a leaf Container. The page's markdown has been split into
`Paragraph`s by `ParagraphSplitter` (`src.ingest.markdown.paragraph_splitter`);
the `ContainerPage.text` property recovers the joined form
(blank-line-separated) for consumers that want a single blob.

`Paragraph` is the atomic text unit — kept minimal in v1 (`text`
only) so consumers can take the unit at face value. Fields like
`kind` (heading / list / table / prose), `embedding`, or `bbox`
belong here when concrete RAG / display requirements call for them.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class Paragraph(BaseModel):
    text: str


class ContainerPage(BaseModel):
    page: int
    paragraphs: list[Paragraph] = Field(default_factory=list)

    @property
    def text(self) -> str:
        """Joined markdown view of this page — blank-line-separated."""
        return "\n\n".join(p.text for p in self.paragraphs)

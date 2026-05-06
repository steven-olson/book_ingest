"""Paragraph — the atomic text unit of the data hierarchy.

`Book` → `Container` (recursive) → `ContainerPage` → `Paragraph`.
Paragraphs are produced from a `ContainerPage`'s page-level markdown
by `ParagraphSplitter` (`src.ingest.markdown.paragraph_splitter`).

Kept minimal in v1 — `text` only — so consumers can take the unit at
face value. Fields like `kind` (heading / list / table / prose),
`embedding`, or `bbox` belong here when concrete RAG / display
requirements call for them.
"""

from __future__ import annotations

from pydantic import BaseModel


class Paragraph(BaseModel):
    text: str

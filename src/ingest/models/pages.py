"""Per-page markdown produced by the extraction and cleaning phases.

`RawPageMarkdown` is the direct output of the pymupdf4llm extractor —
it still carries OCR/PDF artifacts (soft hyphens, ligatures, broken-word
splits, …). `CleanedPageMarkdown` is what the cleaner returns and what
every downstream consumer (TOC parsing, leaf detection, page slicing)
expects to read. Two distinct types so the transformation stays visible
in the pipeline's signatures.
"""

from __future__ import annotations

from pydantic import BaseModel


class RawPageMarkdown(BaseModel):
    """Per-page markdown straight from extraction. Index `i` is page `i`."""

    pages: list[str]


class CleanedPageMarkdown(BaseModel):
    """Per-page markdown after artifact cleanup. Index `i` is page `i`."""

    pages: list[str]

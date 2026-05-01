"""Page-level cleaning model.

The extraction-stage models (ExtractedDocument / ExtractedPage /
PageHeading) live in `extraction.py` alongside the parser's internal
dataclasses. This file holds only the cleaning-stage model.
"""

from __future__ import annotations

from pydantic import BaseModel


class CleanedPageMarkdown(BaseModel):
    """Per-page markdown after artifact cleanup. Index `i` is page `i`."""

    pages: list[str]

"""Run pymupdf4llm's layout pipeline once and harvest both markdown and
structural heading info from the same parse.

We call `parse_document` directly (rather than the wrapping
`pymupdf4llm.to_markdown`) so we can:

  - reuse the same parsed document for two outputs: rendered per-page
    markdown (for the cleaner + downstream text consumers) and a list
    of structural `PageHeading`s per page (for `LeafDetector`, which
    no longer has to regex-match `#` lines).
  - render markdown with `header=False, footer=False, ignore_code=True`
    so running headers/footers are dropped at the source and the
    `is_monospaced` heuristic doesn't wrap whole prose paragraphs in
    fenced code blocks.

`parse_document` is the same function `pymupdf4llm.to_markdown` calls
internally — splitting the call here adds no extra cost.
"""

from __future__ import annotations

import logging

from pymupdf4llm.helpers.document_layout import LayoutBox, parse_document

from src.ingest.models import ExtractedDocument, ExtractedPage, PageHeading
from src.misc import timer

log = logging.getLogger(__name__)

_HEADING_LEVELS = {"title": 1, "section-header": 2}


class MarkdownExtractor:
    def __init__(self, file_path: str):
        self.file_path = file_path

    @timer
    def extract(self) -> ExtractedDocument:
        parsed = parse_document(self.file_path)
        chunks = parsed.to_markdown(
            header=False,
            footer=False,
            ignore_code=True,
            page_chunks=True,
        )
        pages: list[ExtractedPage] = []
        for layout, chunk in zip(parsed.pages, chunks):
            headings = [
                PageHeading(level=_HEADING_LEVELS[box.boxclass], text=text)
                for box in layout.boxes
                if box.boxclass in _HEADING_LEVELS
                for text in [_box_text(box)]
                if text
            ]
            pages.append(
                ExtractedPage(
                    page_number=layout.page_number,
                    markdown=chunk["text"],
                    headings=headings,
                )
            )
        return ExtractedDocument(pages=pages)


def _box_text(box: LayoutBox) -> str:
    """Plain text from a box's textlines, with inline styling stripped."""
    if not box.textlines:
        return ""
    parts: list[str] = []
    for line in box.textlines:
        for span in line.get("spans", []):
            text = span.get("text", "")
            if text:
                parts.append(text)
    return " ".join(parts).strip()

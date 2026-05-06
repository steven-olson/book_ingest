"""Pick which TOC source to use for the tree builder.

Three sources, in preference order:

  1. The PDF's embedded TOC (`pymupdf.Document.get_toc`), already
     captured into `ExtractedDocument.embedded_toc` upstream.
  2. The printed Contents page parsed out of the cleaned page
     markdown by `PrintedTocExtractor`.
  3. `None`, which signals the tree builder to produce a single-root
     fallback covering every page.

The ingest pipeline calls `select()` and hands the result straight to
`TocTreeBuilder`. All branching, fallback decisions, and log lines
live here so the pipeline stays a flat sequence of orchestrator steps.
"""

from __future__ import annotations

import logging

from src.ingest.models import CleanedPageMarkdown, ExtractedDocument, TocEntry
from src.ingest.toc.printed_toc import PrintedTocExtractor

log = logging.getLogger(__name__)


class TocSourceSelector:
    def __init__(
        self,
        extracted: ExtractedDocument,
        cleaned: CleanedPageMarkdown,
    ):
        self.extracted = extracted
        self.cleaned = cleaned

    def select(self) -> list[TocEntry] | None:
        if self.extracted.embedded_toc:
            entries = self.extracted.embedded_toc
            log.info("toc: using embedded TOC (%d entries)", len(entries))
            return list(entries)

        printed = PrintedTocExtractor(self.cleaned.pages).extract()
        if printed and len(printed) >= 2:
            log.info("toc: using printed Contents page (%d entries)", len(printed))
            return printed

        log.info("toc: no TOC source available, using single-root fallback")
        return None

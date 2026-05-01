"""Wrap pymupdf4llm to produce per-page markdown for a PDF.

Optionally runs each page's markdown through MarkdownCleaner to scrub
common OCR/PDF artifacts (soft hyphens, ligatures, slash-letter glyph
misreads, broken-word joins). Cleanup is on by default; pass clean=False
to compare against raw output.
"""

from __future__ import annotations

import logging
from collections import Counter

import pymupdf4llm

from src.ingest.markdown.markdown_cleaner import MarkdownCleaner
from src.misc import timer

log = logging.getLogger(__name__)


class MarkdownExtractor:
    def __init__(self, file_path: str, clean: bool = True):
        self.file_path = file_path
        self.cleaner = MarkdownCleaner() if clean else None

    def page_markdown(self) -> list[str]:
        chunks = self._get_chunks()
        pages = self._get_pages(chunks)
        if self.cleaner is None:
            return pages
        cleaned_pages = self._clean_pages(pages)
        return cleaned_pages

    @timer
    def _clean_pages(self, pages) -> list[str]:
        totals: Counter = Counter()
        cleaned: list[str] = []
        for page in pages:
            result = self.cleaner.clean(page)
            cleaned.append(result.text)
            totals.update(result.counts)
        if totals:
            log.info("markdown cleanup: %s", dict(totals))
        return cleaned

    @timer
    def _get_chunks(self):
        chunks = pymupdf4llm.to_markdown(
            self.file_path, page_chunks=True, show_progress=False
        )
        return chunks

    @timer
    def _get_pages(self, chunks) -> list[str]:
        pages = [chunk["text"] for chunk in chunks]
        return pages

"""Wrap pymupdf4llm to produce per-page markdown for a PDF.

Extraction only — cleaning is a separate concern (see MarkdownCleaner).
"""

from __future__ import annotations

import logging

import pymupdf4llm

from src.misc import timer

log = logging.getLogger(__name__)


class MarkdownExtractor:
    def __init__(self, file_path: str):
        self.file_path = file_path

    @timer
    def extract_pages(self) -> list[str]:
        chunks = pymupdf4llm.to_markdown(
            self.file_path, page_chunks=True, show_progress=False
        )
        return [chunk["text"] for chunk in chunks]

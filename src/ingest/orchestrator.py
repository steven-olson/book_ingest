"""Top-level ingest pipeline: PDF on disk -> `Book`.

`PdfIngestOrchestrator` is the orchestrator. `run` is a flat sequence of four
stage calls. Each stage is a self-contained sub-module with its own
generic entry-point class; this class doesn't own any of the real
logic — only the order things happen in and the data flow between
stages:

  1. extract per-page markdown from PDF      -> markdown_extractor.MarkdownExtractor
  2. clean per-page markdown                  -> markdown_cleaner.MarkdownCleaner
  3. figure out the book's container schema   -> book_structurer.BookStructurer
  4. populate the schema and produce a Book   -> book_assembler.BookAssembler
"""

from __future__ import annotations

import logging
from pathlib import Path

from src.ingest.book_assembler import BookAssembler
from src.ingest.book_structurer import BookStructurer
from src.ingest.markdown_cleaner import MarkdownCleaner
from src.ingest.markdown_extractor import MarkdownExtractor
from src.ingest.models import Book, Id

log = logging.getLogger(__name__)


class PdfIngestOrchestrator:
    def __init__(self, file_path: str | Path):
        self.file_path = Path(file_path)

    def run(self) -> Book:
        book_id = Id.book_seed(self.file_path)
        log.info("ingesting %s (book_id=%s)", self.file_path, book_id[:8])

        # Get extracted, cleaned markdown
        extracted = MarkdownExtractor(self.file_path).extract()
        cleaned = MarkdownCleaner().clean_document(extracted)
        title = self._book_title(extracted.metadata, self.file_path)

        # Understand the book's structure and organize the markdown accordingly
        skeleton = BookStructurer(book_id, title).build(extracted, cleaned)
        book = BookAssembler(book_id, title).assemble(skeleton, cleaned, extracted)

        return book

    @staticmethod
    def _book_title(metadata: dict, file_path: Path) -> str:
        """Prefer the PDF's own metadata title; fall back to the file stem."""
        return (metadata.get("title") or "").strip() or file_path.stem

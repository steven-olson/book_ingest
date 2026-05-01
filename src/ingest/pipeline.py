"""Top-level ingest pipeline: PDF on disk -> Book.

`PdfIngestor.run` is a thin coordinator. It opens the PDF and dispatches
to one self-contained sub-package per phase, then returns the assembled
Book:

    1. extract per-page markdown   -> markdown
    2. parse the table of contents -> toc
    3. assemble the Book tree       -> assembly
       (TOC structure + page markdown -> typed Container tree)
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Optional

import pymupdf

from src.ingest.assembly.book_builder import BookBuilder
from src.ingest.markdown.markdown_extractor import MarkdownExtractor
from src.ingest.models import Book
from src.ingest.toc.parser import TocParser

log = logging.getLogger(__name__)


class PdfIngestor:
    def __init__(self, file_path: str | Path):
        self.file_path = Path(file_path)
        self.title = self.file_path.stem
        self.seed = _file_seed(self.file_path)

        self.document: Optional[pymupdf.Document] = None

    def run_new(self):
        self._initialize()
        self.document = self._load_document()
        self._get_pages()
        self._clean_pages()
        self._get_containers()
        self._build_book()
        self._cleanup()

    def _initialize(self):
        pass

    def _cleanup(self):
        self.document.close()

    def _load_document(self) -> pymupdf.Document:
        return pymupdf.open(self.file_path)

    def _get_pages(self):
        pass

    def _clean_pages(self):
        pass

    def _get_containers(self):
        pass

    def _build_book(self):
        pass

    def run(self) -> Book:
        log.info("ingesting %s", self.file_path)

        with pymupdf.open(self.file_path) as doc:
            # 1. Generate cleaned per-page markdown.
            page_markdown = MarkdownExtractor(str(self.file_path)).page_markdown()
            log.info("extracted markdown for %d pages", len(page_markdown))

            # 2. Parse the table of contents into a recursive tree.
            #    `page_markdown` is consulted only when the PDF has no
            #    embedded TOC, to fall back on the printed Contents page.
            toc_roots = TocParser(
                toc=doc.get_toc(),
                page_count=doc.page_count,
                fallback_title=self.title,
                page_markdown=page_markdown,
            ).parse()
            log.info("parsed TOC: %d top-level entries", len(toc_roots))

            # 3. Assemble the typed Book tree from TOC + markdown.
            book = BookBuilder(
                page_markdown=page_markdown,
                book_title=self.title,
                file_seed=self.seed,
            ).build(toc_roots, page_count=doc.page_count)
            log.info("built book: %r", book)

        return book


def _file_seed(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()

"""Top-level ingest pipeline: PDF on disk -> Book.

`PdfIngestor` orchestrates the ingest. Each step is a one-line call out
to a focused single-purpose unit; this class doesn't own any of the
real logic, only the order things happen in:

    1. open the PDF                          -> pymupdf
    2. extract per-page markdown             -> markdown.MarkdownExtractor
    3. clean per-page markdown               -> markdown.MarkdownCleaner
    4. pick a TOC source                     -> doc.get_toc / PrintedTocExtractor
    5. build the TocNode tree                -> toc.TocTreeBuilder
    6. build the Container tree skeleton     -> assembly.ContainerSkeletonBuilder
    7. fill TOC-leaves with detected slices  -> assembly.LeafExpander
    8. wrap as a Book                        -> models.Book
    9. close the PDF
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import pymupdf

from src.ingest.assembly.leaf_expander import LeafExpander
from src.ingest.assembly.skeleton_builder import ContainerSkeletonBuilder
from src.ingest.markdown.markdown_cleaner import MarkdownCleaner
from src.ingest.markdown.markdown_extractor import MarkdownExtractor
from src.ingest.models import Book, Container, hash_id
from src.ingest.toc.parser import TocNode, TocTreeBuilder
from src.ingest.toc.printed_toc import PrintedTocExtractor

log = logging.getLogger(__name__)


class PdfIngestor:
    def __init__(self, file_path: str | Path):
        self.file_path = Path(file_path)
        self.title = self.file_path.stem
        self.seed = _file_seed(self.file_path)

        self.document: pymupdf.Document
        self.book_id: str
        self.pages: list[str] = []
        self.toc_entries: list[tuple[int, str, int]] | None = None
        self.toc_nodes: list[TocNode] = []
        self.containers: list[Container] = []
        self.book: Book

    def run(self) -> Book:
        self._initialize()
        self.document = self._load_document()
        self._get_pages()
        self._clean_pages()
        self._get_toc_entries()
        self._build_toc_tree()
        self._build_container_skeleton()
        self._expand_leaves()
        self._wrap_book()
        self._cleanup()
        return self.book

    def _initialize(self) -> None:
        log.info("ingesting %s", self.file_path)
        self.book_id = hash_id(self.seed, "book")

    def _load_document(self) -> pymupdf.Document:
        return pymupdf.open(self.file_path)

    def _get_pages(self) -> None:
        self.pages = MarkdownExtractor(str(self.file_path)).extract_pages()

    def _clean_pages(self) -> None:
        self.pages = MarkdownCleaner().clean_pages(self.pages)

    def _get_toc_entries(self) -> None:
        embedded = self.document.get_toc()
        if embedded:
            log.info("toc: using embedded TOC (%d entries)", len(embedded))
            self.toc_entries = embedded
            return
        printed = PrintedTocExtractor(self.pages).extract()
        if printed and len(printed) >= 2:
            log.info("toc: using printed Contents page (%d entries)", len(printed))
            self.toc_entries = printed
            return
        log.info("toc: no TOC source available, using single-root fallback")
        self.toc_entries = None

    def _build_toc_tree(self) -> None:
        self.toc_nodes = TocTreeBuilder(
            entries=self.toc_entries,
            page_count=self.document.page_count,
            fallback_title=self.title,
        ).build()

    def _build_container_skeleton(self) -> None:
        self.containers = ContainerSkeletonBuilder(self.book_id).build(self.toc_nodes)

    def _expand_leaves(self) -> None:
        LeafExpander(page_markdown=self.pages, book_title=self.title).expand(
            self.containers
        )

    def _wrap_book(self) -> None:
        self.book = Book(
            id=self.book_id,
            title=self.title,
            page_count=self.document.page_count,
            containers=self.containers,
        )

    def _cleanup(self) -> None:
        self.document.close()


def _file_seed(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()

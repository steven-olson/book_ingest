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
from src.ingest.models import (
    Book,
    CleanedPageMarkdown,
    Container,
    ExtractedDocument,
    TocEntry,
    TocNode,
    hash_id,
)
from src.ingest.toc.parser import TocTreeBuilder
from src.ingest.toc.printed_toc import PrintedTocExtractor

log = logging.getLogger(__name__)


class PdfIngestor:
    def __init__(self, file_path: str | Path):
        self.file_path = Path(file_path)
        self.title = self.file_path.stem
        self.seed = _file_seed(self.file_path)

        self.markdown_cleaner = MarkdownCleaner()
        self.markdown_extractor = MarkdownExtractor(str(file_path))
        self.document: pymupdf.Document
        self.book_id: str
        self.extracted: ExtractedDocument
        self.cleaned_pages: CleanedPageMarkdown
        self.toc_entries: list[TocEntry] | None = None
        self.toc_nodes: list[TocNode] = []
        self.containers: list[Container] = []
        self.book: Book

    def run(self) -> Book:
        self._initialize()
        self._load_document()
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
        """Announce the ingest and derive the deterministic book id from
        the file's content hash so re-ingesting the same PDF yields the
        same `Book.id` (and, transitively, the same container ids)."""
        log.info("ingesting %s", self.file_path)
        self.book_id = hash_id(self.seed, "book")

    def _load_document(self) -> None:
        """Open the PDF and stash the pymupdf handle on `self` so later
        steps can read its page count and embedded TOC. Closed in
        `_cleanup`."""
        self.document =  pymupdf.open(self.file_path)

    def _get_pages(self) -> None:
        """Run pymupdf4llm's layout pipeline once: produces both rendered
        per-page markdown and the structural heading info downstream
        steps consume. Index `i` of `extracted.pages` is page `i`."""
        self.extracted = self.markdown_extractor.extract()

    def _clean_pages(self) -> None:
        """Scrub OCR/PDF artifacts (soft hyphens, ligatures, broken
        joins, …) from each page's markdown. Structural box info is
        unaffected and stays on `self.extracted`."""
        cleaned = self.markdown_cleaner.clean_pages(
            [p.markdown for p in self.extracted.pages]
        )
        self.cleaned_pages = CleanedPageMarkdown(pages=cleaned)

    def _get_toc_entries(self) -> None:
        """Pick which TOC source to use: prefer the PDF's embedded TOC,
        fall back to parsing the printed Contents page from page
        markdown, else `None` (which triggers a single-root fallback in
        the tree builder). Emits one log line per branch."""
        embedded = self.document.get_toc()
        if embedded:
            log.info("toc: using embedded TOC (%d entries)", len(embedded))
            self.toc_entries = [
                TocEntry(level=lvl, title=title, page=page)
                for lvl, title, page in embedded
            ]
            return
        printed = PrintedTocExtractor(self.cleaned_pages.pages).extract()
        if printed and len(printed) >= 2:
            log.info("toc: using printed Contents page (%d entries)", len(printed))
            self.toc_entries = printed
            return
        log.info("toc: no TOC source available, using single-root fallback")
        self.toc_entries = None

    def _build_toc_tree(self) -> None:
        """Turn the flat TOC entries (or `None`) into a recursive
        `TocNode` tree, with end-page ranges resolved and mixed-children
        wrapper entries collapsed."""
        self.toc_nodes = TocTreeBuilder(
            entries=self.toc_entries,
            page_count=self.document.page_count,
            fallback_title=self.title,
        ).build()

    def _build_container_skeleton(self) -> None:
        """Convert the TOC tree into a typed `Container` tree of the
        same shape, with deterministic hash ids. TOC-leaf containers
        come back empty (no children, no pages); `_expand_leaves`
        fills them."""
        self.containers = ContainerSkeletonBuilder(self.book_id).build(self.toc_nodes)

    def _expand_leaves(self) -> None:
        """Walk the skeleton tree and fill every TOC-leaf container —
        either subdividing it via heading detection into detector-derived
        sub-containers with sliced pages, or assigning it its own
        per-page page blocks when no useful subdivision exists."""
        LeafExpander(
            page_markdown=self.cleaned_pages.pages,
            page_headings=[p.headings for p in self.extracted.pages],
            book_title=self.title,
        ).expand(self.containers)

    def _wrap_book(self) -> None:
        """Bundle the finalized container tree with the book metadata
        into the `Book` model that `run` returns."""
        self.book = Book(
            id=self.book_id,
            title=self.title,
            page_count=self.document.page_count,
            containers=self.containers,
        )

    def _cleanup(self) -> None:
        """Close the pymupdf handle opened in `_load_document` so its
        file descriptor and native resources are released."""
        self.document.close()


def _file_seed(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()

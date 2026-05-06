"""Top-level ingest pipeline: PDF on disk -> Book.

`PdfIngestor` is the orchestrator. `run` is a flat sequence of one-line
steps; every step is a single-purpose unit owned by another module.
This class doesn't own any of the real logic — only the order things
happen in and the data flow between steps:

    1. derive a deterministic book id from the PDF's content hash
    2. extract per-page markdown                  -> markdown.MarkdownExtractor
    3. clean per-page markdown                    -> markdown.MarkdownCleaner
    4. pick a TOC source                          -> toc.TocSourceSelector
    5. build the TocNode tree                     -> toc.TocTreeBuilder
    6. build the Container tree skeleton          -> assembly.ContainerSkeletonBuilder
    7. fill TOC-leaves with detected slices       -> assembly.LeafExpander
    8. wrap as a Book                             -> models.Book
"""

from __future__ import annotations

import logging
from pathlib import Path

from src.ingest.assembly.leaf_expander import LeafExpander
from src.ingest.assembly.skeleton_builder import ContainerSkeletonBuilder
from src.ingest.markdown.markdown_cleaner import MarkdownCleaner
from src.ingest.markdown.markdown_extractor import MarkdownExtractor
from src.ingest.markdown.paragraph_splitter import ParagraphSplitter
from src.ingest.models import Book, book_seed_id
from src.ingest.toc.parser import TocTreeBuilder
from src.ingest.toc.source_selector import TocSourceSelector

log = logging.getLogger(__name__)


class PdfIngestor:
    def __init__(self, file_path: str | Path):
        self.file_path = Path(file_path)

    def run(self) -> Book:
        book_id = book_seed_id(self.file_path)
        log.info("ingesting %s (book_id=%s)", self.file_path, book_id[:8])

        extracted = MarkdownExtractor(self.file_path).extract()
        cleaned = MarkdownCleaner().clean_document(extracted)

        title = _book_title(extracted.metadata, self.file_path)

        toc_entries = TocSourceSelector(extracted, cleaned).select()
        toc_nodes = TocTreeBuilder(
            entries=toc_entries,
            page_count=extracted.page_count,
            fallback_title=title,
        ).build()

        containers = ContainerSkeletonBuilder(book_id).build(toc_nodes)
        LeafExpander(
            page_markdown=cleaned.pages,
            page_headings=[p.headings for p in extracted.pages],
            book_title=title,
            paragraph_splitter=ParagraphSplitter(),
        ).expand(containers)

        return Book(
            id=book_id,
            title=title,
            page_count=extracted.page_count,
            containers=containers,
        )


def _book_title(metadata: dict, file_path: Path) -> str:
    """Prefer the PDF's own metadata title; fall back to the file stem."""
    return (metadata.get("title") or "").strip() or file_path.stem

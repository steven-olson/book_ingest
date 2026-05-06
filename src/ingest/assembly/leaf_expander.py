"""Fill TOC-leaf containers via heading detection + page slicing.

Walks the Container tree produced by ContainerSkeletonBuilder. Any
container that comes in empty (no children, no pages) is a TOC-leaf —
we run the LeafDetector on it and either:

  - subdivide it: children are detector-derived sub-containers carrying
    sliced page content; the leaf becomes an internal node.
  - keep it as a leaf: its own page range is sliced into per-page blocks
    and assigned to `pages`.

Containers that already have children (built from non-leaf TOC nodes)
are recursed into so their TOC-leaf descendants get expanded too.
"""

from __future__ import annotations

from src.ingest.assembly.leaf_detection import LeafDetector
from src.ingest.assembly.leaf_slicing import slice_leaves
from src.ingest.markdown.paragraph_splitter import ParagraphSplitter
from src.ingest.models import Container, PageHeading, hash_id
from src.misc import timer


class LeafExpander:
    def __init__(
        self,
        page_markdown: list[str],
        page_headings: list[list[PageHeading]],
        book_title: str,
        paragraph_splitter: ParagraphSplitter,
    ):
        self._page_markdown = page_markdown
        self._paragraph_splitter = paragraph_splitter
        self._detector = LeafDetector(
            page_markdown=page_markdown,
            page_headings=page_headings,
            book_title=book_title,
        )

    @timer
    def expand(self, containers: list[Container]) -> None:
        self._expand(containers, ancestor_titles=[])

    def _expand(
        self, containers: list[Container], ancestor_titles: list[str]
    ) -> None:
        for container in containers:
            if container.children:
                self._expand(
                    container.children,
                    ancestor_titles=[*ancestor_titles, container.title],
                )
                continue
            self._expand_leaf(container, ancestor_titles=ancestor_titles)

    def _expand_leaf(
        self, container: Container, ancestor_titles: list[str]
    ) -> None:
        skeletons = self._detector.detect(container, ancestor_titles=ancestor_titles)
        container_pages = self._page_markdown[
            container.start_page : container.end_page + 1
        ]

        if skeletons:
            per_leaf_pages = slice_leaves(
                skeletons, container, container_pages, self._paragraph_splitter
            )
            container.children = [
                skel.model_copy(
                    update={
                        "id": hash_id(container.id, "container", idx),
                        "pages": pages,
                    }
                )
                for idx, (skel, pages) in enumerate(zip(skeletons, per_leaf_pages))
            ]
            return

        container.pages = slice_leaves(
            [container], container, container_pages, self._paragraph_splitter
        )[0]

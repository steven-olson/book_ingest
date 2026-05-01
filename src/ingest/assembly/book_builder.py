"""Build a typed Book/Container tree from a TOC and per-page markdown.

`BookBuilder.build` walks the TOC tree (preserving its declared depth)
and produces typed `Container` objects with deterministic ids. At any
TOC leaf that's long enough, the leaf detector tries to find finer
heading-bounded subdivisions: when it does, the slicer turns those
heading positions into per-page markdown blocks and the leaf becomes an
internal container with detector-derived children. Otherwise the
container stays a leaf and carries its own pages.

Each container's id is `hash_id(parent_id, "container", position)`, so
re-ingesting the same PDF produces stable ids; top-level containers use
`book_id` as their parent.
"""

from __future__ import annotations

from src.ingest.assembly.leaf_detection import LeafDetector
from src.ingest.assembly.leaf_slicing import slice_leaves
from src.ingest.models import Book, Container, ContainerPage, hash_id
from src.ingest.toc.parser import TocNode
from src.misc import timer


class BookBuilder:
    def __init__(
        self,
        page_markdown: list[str],
        book_title: str,
        file_seed: str,
    ):
        self._page_markdown = page_markdown
        self._book_title = book_title
        self._file_seed = file_seed
        self._detector = LeafDetector(page_markdown, book_title)

    @timer
    def build(self, toc_roots: list[TocNode], page_count: int) -> Book:
        book_id = hash_id(self._file_seed, "book")
        containers = [
            self._build_container(
                node, parent_id=book_id, position=idx, ancestor_titles=[]
            )
            for idx, node in enumerate(toc_roots)
        ]
        return Book(
            id=book_id,
            title=self._book_title,
            page_count=page_count,
            containers=containers,
        )

    def _build_container(
        self,
        node: TocNode,
        parent_id: str,
        position: int,
        ancestor_titles: list[str],
    ) -> Container:
        container_id = hash_id(parent_id, "container", position)
        container = Container(
            id=container_id,
            title=node.title,
            start_page=node.start_page,
            end_page=node.end_page,
        )
        if node.children:
            container.children = [
                self._build_container(
                    child,
                    parent_id=container_id,
                    position=idx,
                    ancestor_titles=[*ancestor_titles, node.title],
                )
                for idx, child in enumerate(node.children)
            ]
        else:
            container.children, container.pages = self._expand_leaf(
                container, ancestor_titles=ancestor_titles
            )
        return container

    def _expand_leaf(
        self, container: Container, ancestor_titles: list[str]
    ) -> tuple[list[Container], list[ContainerPage]]:
        """Decide whether `container` should stay a leaf with its own pages
        or become an internal node with detector-derived children.

        Returns `(children, pages)` — exactly one of the two will be
        non-empty (or both empty if the container's range is blank).
        """
        skeletons = self._detector.detect(container, ancestor_titles=ancestor_titles)
        container_pages = self._page_markdown[
            container.start_page : container.end_page + 1
        ]

        if skeletons:
            per_leaf_pages = slice_leaves(skeletons, container, container_pages)
            children = [
                skel.model_copy(
                    update={
                        "id": hash_id(container.id, "container", idx),
                        "pages": pages,
                    }
                )
                for idx, (skel, pages) in enumerate(zip(skeletons, per_leaf_pages))
            ]
            return children, []

        # No useful subdivision — `container` itself is the leaf. Slice
        # the whole range into per-page blocks so the writer can fan out
        # one row per page.
        own_pages = slice_leaves([container], container, container_pages)[0]
        return [], own_pages

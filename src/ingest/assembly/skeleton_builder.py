"""Build a Container tree from a TocNode tree.

Pure structural conversion — preserves TOC shape, assigns deterministic
hash-based ids, and leaves every TOC-leaf container empty (no children,
no pages). Filling those leaves in is the LeafExpander's job.

Each container's id is `hash_id(parent_id, "container", position)`, so
re-ingesting the same PDF produces stable ids; top-level containers use
`book_id` as their parent.
"""

from __future__ import annotations

from src.ingest.models import Container, hash_id
from src.ingest.toc.parser import TocNode


class ContainerSkeletonBuilder:
    def __init__(self, book_id: str):
        self._book_id = book_id

    def build(self, toc_nodes: list[TocNode]) -> list[Container]:
        return [
            self._build_container(node, parent_id=self._book_id, position=idx)
            for idx, node in enumerate(toc_nodes)
        ]

    def _build_container(
        self, node: TocNode, parent_id: str, position: int
    ) -> Container:
        container_id = hash_id(parent_id, "container", position)
        children = [
            self._build_container(child, parent_id=container_id, position=idx)
            for idx, child in enumerate(node.children)
        ]
        return Container(
            id=container_id,
            title=node.title,
            start_page=node.start_page,
            end_page=node.end_page,
            children=children,
        )

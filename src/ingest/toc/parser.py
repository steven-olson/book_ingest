"""Build a recursive `TocNode` tree from pre-selected flat TOC entries.

Source selection — embedded TOC vs printed Contents page vs single-root
fallback — is the pipeline's job; this module only knows how to turn a
flat `(level, title, page)` list into a tree (or, when given `None`,
produce the single-root fallback covering every page).

Wrapper nodes whose children mix leaves and non-leaves (e.g. a
"Contents" entry holding both standalone preface entries and Parts) are
discarded — their children are surfaced one level up. The tree is
otherwise preserved at whatever depth the entries declare.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from src.misc import timer

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class TocNode:
    title: str
    start_page: int
    end_page: int
    children: list["TocNode"] = field(default_factory=list)

    def is_leaf(self) -> bool:
        return not self.children


class TocTreeBuilder:
    def __init__(
        self,
        entries: list[tuple[int, str, int]] | None,
        page_count: int,
        fallback_title: str,
    ):
        self.entries = entries
        self.page_count = page_count
        self.fallback_title = fallback_title

    @timer
    def build(self) -> list[TocNode]:
        if not self.entries:
            log.info("toc: no entries supplied, falling back to single root")
            return [
                TocNode(
                    title=self.fallback_title,
                    start_page=0,
                    end_page=self.page_count - 1,
                )
            ]

        cleaned = [
            (lvl, self._clean_title(t), max(0, page - 1))
            for lvl, t, page in self.entries
        ]
        raw = self._build_tree(cleaned, self.page_count)
        return self._extract_tree(raw)

    @staticmethod
    def _clean_title(title: str) -> str:
        return " ".join(title.replace("\r", " ").replace("\n", " ").split())

    @classmethod
    def _build_tree(
        cls, entries: list[tuple[int, str, int]], page_count: int
    ) -> list[dict[str, Any]]:
        roots: list[dict[str, Any]] = []
        stack: list[tuple[int, dict[str, Any]]] = []

        for level, title, start in entries:
            node: dict[str, Any] = {
                "title": title,
                "start": start,
                "end": 0,
                "children": [],
            }
            while stack and stack[-1][0] >= level:
                stack.pop()
            (stack[-1][1]["children"] if stack else roots).append(node)
            stack.append((level, node))

        cls._assign_end_pages(roots, page_count - 1)
        return roots

    @classmethod
    def _assign_end_pages(
        cls, siblings: list[dict[str, Any]], parent_end: int
    ) -> None:
        for i, node in enumerate(siblings):
            if i + 1 < len(siblings):
                node["end"] = max(node["start"], siblings[i + 1]["start"] - 1)
            else:
                node["end"] = parent_end
            cls._assign_end_pages(node["children"], node["end"])

    @classmethod
    def _extract_tree(cls, nodes: list[dict[str, Any]]) -> list[TocNode]:
        """Convert raw dict nodes into TocNodes, discarding mixed wrappers.

        A node whose children are a mix of leaves and non-leaves looks
        like junk (typically a "Contents" entry that holds both standalone
        front-matter and Parts) — its children are surfaced one level up
        and the wrapper itself is dropped. Otherwise the node is kept as
        declared.
        """
        out: list[TocNode] = []
        for node in nodes:
            children = node["children"]
            if children and cls._has_mixed_children(children):
                out.extend(cls._extract_tree(children))
                continue
            out.append(
                TocNode(
                    title=node["title"],
                    start_page=node["start"],
                    end_page=node["end"],
                    children=cls._extract_tree(children),
                )
            )
        return out

    @staticmethod
    def _has_mixed_children(children: list[dict[str, Any]]) -> bool:
        has_leaves = any(not c["children"] for c in children)
        has_branches = any(c["children"] for c in children)
        return has_leaves and has_branches

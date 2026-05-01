"""Parse a TOC into a recursive tree of nodes.

This module's output is *just structure* — page ranges, titles, and
nesting. Turning nodes into typed `Container` objects is the assembler's
job.

`TocParser.parse` tries three sources in order:

    1. the embedded TOC reported by pymupdf (`doc.get_toc()`)
    2. the printed Contents page in the PDF body, parsed from extracted
       per-page markdown — see `printed_toc.PrintedTocExtractor`
    3. a single-root fallback covering every page, used when neither of
       the above produces a usable tree

Wrapper nodes whose children mix leaves and non-leaves (e.g. a
"Contents" entry holding both standalone preface entries and Parts) are
discarded — their children are surfaced one level up. The TOC tree is
otherwise preserved at whatever depth the source declares.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from src.ingest.toc.printed_toc import PrintedTocExtractor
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


class TocParser:
    def __init__(
        self,
        toc: list,
        page_count: int,
        fallback_title: str,
        page_markdown: list[str] | None = None,
    ):
        self.toc = toc
        self.page_count = page_count
        self.fallback_title = fallback_title
        self.page_markdown = page_markdown

    @timer
    def parse(self) -> list[TocNode]:
        if self.toc:
            log.info("toc: using embedded TOC (%d entries)", len(self.toc))
            return self._build_from_entries(self.toc)

        printed = self._try_printed_toc()
        if printed is not None:
            log.info("toc: using printed Contents page (%d entries)", len(printed))
            return self._build_from_entries(printed)

        log.info("toc: no TOC source available, falling back to single root")
        return [
            TocNode(
                title=self.fallback_title,
                start_page=0,
                end_page=self.page_count - 1,
            )
        ]

    def _try_printed_toc(self) -> list[tuple[int, str, int]] | None:
        if self.page_markdown is None:
            return None
        entries = PrintedTocExtractor(self.page_markdown).extract()
        if not entries or len(entries) < 2:
            return None
        return entries

    def _build_from_entries(
        self, entries: list[tuple[int, str, int]]
    ) -> list[TocNode]:
        cleaned = [
            (lvl, self._clean_title(t), max(0, page - 1)) for lvl, t, page in entries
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

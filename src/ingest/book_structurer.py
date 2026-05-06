"""Stage 3 of ingest: figure out the structure of the book.

Output is the "schema" — a list of empty `Container`s mirroring the
book's table of contents, with deterministic ids, titles, and page
ranges, but no children or pages set on TOC-leaves. The schema is the
shape `BookAssembler` later fills with content.

Three sub-tasks, each its own helper class:

  - `_TocTreeBuilder`     : flat `TocEntry` rows → recursive `TocNode`
                            tree (with end-page ranges resolved and
                            mixed-children wrapper entries collapsed).
  - `_SkeletonBuilder`    : `TocNode` tree → typed `Container` tree
                            with deterministic hash ids.
  - `_PrintedTocExtractor`: when no embedded TOC exists, parse the
                            printed Contents page out of the cleaned
                            page markdown.

`BookStructurer` itself owns the TOC source-selection step (embedded
→ printed → fallback) and orchestrates the sub-classes.

Entry point: `BookStructurer(book_id, fallback_title).build(extracted, cleaned)`.
"""

from __future__ import annotations

import logging
import re
from difflib import SequenceMatcher
from typing import Any

from src.ingest.models import (
    CleanedPageMarkdown,
    Container,
    ExtractedDocument,
    Id,
    TocEntry,
    TocNode,
)
from src.misc import timer

log = logging.getLogger(__name__)


class BookStructurer:
    """Build the empty container skeleton for a book."""

    def __init__(self, book_id: str, fallback_title: str):
        self.book_id = book_id
        self.fallback_title = fallback_title

    @timer
    def build(
        self,
        extracted: ExtractedDocument,
        cleaned: CleanedPageMarkdown,
    ) -> list[Container]:
        toc_entries = self._select_toc_source(extracted, cleaned)
        toc_nodes = _TocTreeBuilder.build(
            entries=toc_entries,
            page_count=extracted.page_count,
            fallback_title=self.fallback_title,
        )
        return _SkeletonBuilder.build(toc_nodes, self.book_id)

    @staticmethod
    def _select_toc_source(
        extracted: ExtractedDocument,
        cleaned: CleanedPageMarkdown,
    ) -> list[TocEntry] | None:
        """Pick which TOC source to use, in preference order:

        1. The PDF's embedded TOC (already on `extracted.embedded_toc`).
        2. The printed Contents page parsed out of cleaned page markdown.
        3. `None` — signals the tree builder to produce a single-root
           fallback covering every page.
        """
        if extracted.embedded_toc:
            entries = extracted.embedded_toc
            log.info("toc: using embedded TOC (%d entries)", len(entries))
            return list(entries)

        printed = _PrintedTocExtractor.extract(cleaned.pages)
        if printed and len(printed) >= 2:
            log.info(
                "toc: using printed Contents page (%d entries)", len(printed)
            )
            return printed

        log.info("toc: no TOC source available, using single-root fallback")
        return None


class _TocTreeBuilder:
    """Turn flat `TocEntry` rows (or `None`) into a recursive `TocNode`
    tree. All static — no per-build state worth holding.

    Wrapper nodes whose children mix leaves and non-leaves (e.g. a
    "Contents" entry holding both standalone preface entries and
    Parts) are discarded — their children are surfaced one level up.
    The tree is otherwise preserved at whatever depth the entries
    declare.
    """

    @classmethod
    def build(
        cls,
        entries: list[TocEntry] | None,
        page_count: int,
        fallback_title: str,
    ) -> list[TocNode]:
        if not entries:
            log.info("toc: no entries supplied, falling back to single root")
            return [
                TocNode(
                    title=fallback_title,
                    start_page=0,
                    end_page=page_count - 1,
                )
            ]

        cleaned = [
            (entry.level, cls._clean_title(entry.title), max(0, entry.page - 1))
            for entry in entries
        ]
        raw = cls._build_raw_tree(cleaned, page_count)
        return cls._extract_tree(raw)

    @staticmethod
    def _clean_title(title: str) -> str:
        return " ".join(title.replace("\r", " ").replace("\n", " ").split())

    @classmethod
    def _build_raw_tree(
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


class _SkeletonBuilder:
    """Map a `TocNode` tree to an empty `Container` skeleton.

    Each container's id is `Id.hash(hash_parent_id, "container", position)`,
    where `hash_parent_id` is the parent container's id (or `book_id`
    for top-level containers, so re-ingesting the same PDF produces
    stable ids end-to-end).

    Two parent-related fields land on every container:

      - `parent_id` — id of the immediately enclosing container, or
                      `None` for top-level containers (their parent is
                      the book).
      - `book_id`   — id of the owning book, threaded down the tree.

    TOC-leaf containers come back empty (no children, no paragraphs);
    the assembler fills those in.
    """

    @classmethod
    def build(cls, toc_nodes: list[TocNode], book_id: str) -> list[Container]:
        return [
            cls._build_container(
                node,
                hash_parent_id=book_id,
                container_parent_id=None,
                book_id=book_id,
                position=idx,
            )
            for idx, node in enumerate(toc_nodes)
        ]

    @classmethod
    def _build_container(
        cls,
        node: TocNode,
        hash_parent_id: str,
        container_parent_id: str | None,
        book_id: str,
        position: int,
    ) -> Container:
        container_id = Id.hash(hash_parent_id, "container", position)
        children = [
            cls._build_container(
                child,
                hash_parent_id=container_id,
                container_parent_id=container_id,
                book_id=book_id,
                position=idx,
            )
            for idx, child in enumerate(node.children)
        ]
        return Container(
            id=container_id,
            parent_id=container_parent_id,
            book_id=book_id,
            title=node.title,
            start_page=node.start_page,
            end_page=node.end_page,
            children=children,
        )


class _PrintedTocExtractor:
    """Extract a flat `TocEntry` list from the printed Contents page.

    When `pymupdf.get_toc()` returns nothing, the table of contents is
    still typically printed in the book itself, usually on a "Contents"
    page in the front matter. Four steps:

      1. locate the Contents page in the first ~25 extracted-markdown
         pages by fuzzy-matching the page's first few non-empty lines
         against "contents" / "table of contents".
      2. parse its TOC entries — handling both the markdown-table
         layouts pymupdf4llm tends to produce for columnar TOCs and
         plain-text layouts where each entry is a line ending in a
         page number.
      3. classify entries by hierarchy ("Part X" → branch, numbered
         chapters → child of nearest preceding Part, anything else →
         top-level leaf).
      4. resolve printed page numbers to physical page numbers by
         searching the doc's per-page markdown for each title
         appearing as a heading near the top of a page.

    Resolution is deliberately strict: entries that can't be placed in
    a monotonically increasing physical-page order are dropped (with a
    warning). Dropping a real entry collapses its content into the
    previous entry's range — undetectable, but no content is lost.
    Keeping a mis-placed entry would corrupt the page-range math and
    lose actual text.
    """

    CONTENTS_PAGE_SCAN_LIMIT = 25
    CONTENTS_HEADING_THRESHOLD = 0.85
    HEADING_MATCH_THRESHOLD = 0.75
    MIN_TITLE_LENGTH = 4
    HEADING_LINES_PER_PAGE = 5
    MIN_TABLE_ROWS = 5

    _PART_PATTERN = re.compile(r"^Part\s+[IVXLC0-9]+\b", re.IGNORECASE)
    _CHAPTER_PATTERN = re.compile(r"^\d+\s+\S")
    # Matches "title ... pagenum" with leader dots, multiple spaces, or
    # a single space before a Roman or Arabic numeral at end of line.
    _TRAILING_NUM_PATTERN = re.compile(
        r"^(.*?)(?:\s*\.{2,}\s*|\s{2,}|\s+)([ivxlcdmIVXLCDM]+|\d+)\s*$"
    )
    _CONTENTS_VARIANTS = ("contents", "table of contents")

    @classmethod
    def extract(cls, page_markdown: list[str]) -> list[TocEntry] | None:
        contents_idx = cls._find_contents_page(page_markdown)
        if contents_idx is None:
            log.info(
                "printed-toc: no Contents page in first %d pages",
                cls.CONTENTS_PAGE_SCAN_LIMIT,
            )
            return None
        log.info(
            "printed-toc: found Contents page at physical page %d",
            contents_idx + 1,
        )

        raw = cls._parse_contents_page(page_markdown, contents_idx)
        if len(raw) < 2:
            log.info("printed-toc: only %d entries parsed, giving up", len(raw))
            return None

        classified = cls._classify(raw)
        resolved = cls._resolve_pages(classified, page_markdown, contents_idx)
        log.info(
            "printed-toc: resolved %d/%d entries to physical pages",
            len(resolved),
            len(classified),
        )
        if len(resolved) < 2:
            return None
        return [
            TocEntry(level=level, title=title, page=page)
            for level, title, page in resolved
        ]

    # --- step 1: find the Contents page ---

    @classmethod
    def _find_contents_page(cls, page_markdown: list[str]) -> int | None:
        for idx, md in enumerate(page_markdown[: cls.CONTENTS_PAGE_SCAN_LIMIT]):
            if cls._looks_like_contents_page(md):
                return idx
        return None

    @classmethod
    def _looks_like_contents_page(cls, md: str) -> bool:
        first_lines = [
            l.strip().lstrip("#").strip() for l in md.split("\n") if l.strip()
        ][:5]
        for line in first_lines:
            normalized = cls._norm_alnum(line)
            if not normalized:
                continue
            for variant in cls._CONTENTS_VARIANTS:
                score = SequenceMatcher(
                    None, normalized, cls._norm_alnum(variant)
                ).ratio()
                if score >= cls.CONTENTS_HEADING_THRESHOLD:
                    return True
        return False

    # --- step 2: parse entries from the Contents page ---

    @classmethod
    def _parse_contents_page(
        cls, page_markdown: list[str], idx: int
    ) -> list[tuple[str, str | None]]:
        md = page_markdown[idx]
        lines = md.split("\n")
        table_lines = [l for l in lines if l.strip().startswith("|")]
        if len(table_lines) >= cls.MIN_TABLE_ROWS:
            return cls._merge_rows(cls._parse_table_layout(table_lines))
        return cls._merge_rows(cls._parse_plain_layout(lines))

    @staticmethod
    def _parse_table_layout(lines: list[str]) -> list[tuple[str, str, str]]:
        """pymupdf4llm renders columnar TOCs as markdown tables. Rows
        look like `|prefix|title|pagenum|` (3 cells). Some rows have
        empty cells (`||title|pagenum|`, `|prefix|title||`) — those
        carry the same hierarchy info, just with one column blank.
        """
        rows: list[tuple[str, str, str]] = []
        for line in lines:
            stripped = line.strip()
            if not stripped or "---" in stripped:
                continue
            parts = stripped.split("|")
            # Drop the always-empty leading and trailing splits.
            if len(parts) >= 2:
                parts = parts[1:-1]
            cells = [p.strip() for p in parts]
            if len(cells) == 3:
                rows.append((cells[0], cells[1], cells[2]))
            elif len(cells) == 2:
                rows.append(("", cells[0], cells[1]))
            elif len(cells) == 1 and cells[0]:
                rows.append(("", cells[0], ""))
        return rows

    @classmethod
    def _parse_plain_layout(cls, lines: list[str]) -> list[tuple[str, str, str]]:
        rows: list[tuple[str, str, str]] = []
        contents_normalized = {cls._norm_alnum(v) for v in cls._CONTENTS_VARIANTS}
        for raw in lines:
            line = raw.strip().lstrip("#").strip()
            if not line or cls._norm_alnum(line) in contents_normalized:
                continue
            m = cls._TRAILING_NUM_PATTERN.match(line)
            if m:
                title = m.group(1).strip().rstrip(".").strip()
                pagenum = m.group(2)
                rows.append(("", title, pagenum))
            else:
                rows.append(("", line, ""))
        return rows

    @classmethod
    def _merge_rows(
        cls, rows: list[tuple[str, str, str]]
    ) -> list[tuple[str, str | None]]:
        """Walk rows and accumulate titles across continuation rows.

        A row with non-empty prefix starts a new entry. A row with a
        non-empty page number finalizes the current entry. Bare title
        rows (no prefix, no number) are continuation lines and extend
        the current title.
        """
        out: list[tuple[str, str | None]] = []
        cur_prefix = ""
        cur_title = ""

        def finalize(pagenum: str | None) -> None:
            nonlocal cur_prefix, cur_title
            full = (
                f"{cur_prefix} {cur_title}".strip()
                if cur_prefix
                else cur_title.strip()
            )
            if full and len(full) >= cls.MIN_TITLE_LENGTH:
                out.append((full, pagenum or None))
            cur_prefix = ""
            cur_title = ""

        for prefix, title, pagenum in rows:
            prefix = prefix.strip()
            title = title.strip()
            pagenum = (pagenum or "").strip()

            if prefix:
                if cur_title:
                    finalize(None)
                cur_prefix = prefix
                cur_title = title
            elif title:
                cur_title = (
                    f"{cur_title} {title}".strip() if cur_title else title
                )

            if pagenum:
                finalize(pagenum)

        if cur_title:
            finalize(None)
        return out

    # --- step 3: classify hierarchy ---

    @classmethod
    def _classify(
        cls, raw: list[tuple[str, str | None]]
    ) -> list[tuple[int, str, str | None]]:
        out: list[tuple[int, str, str | None]] = []
        in_part = False
        for title, pagenum in raw:
            if cls._PART_PATTERN.match(title):
                level = 1
                in_part = True
            elif cls._CHAPTER_PATTERN.match(title) and in_part:
                level = 2
            else:
                level = 1
                in_part = False
            out.append((level, title, pagenum))
        return out

    # --- step 4: resolve to physical pages ---

    @classmethod
    def _resolve_pages(
        cls,
        classified: list[tuple[int, str, str | None]],
        page_markdown: list[str],
        contents_idx: int,
    ) -> list[tuple[int, str, int]]:
        """For each entry, search the doc for its title and assign the
        physical page where it appears as a heading.

        Picks the best candidate that yields a monotonically increasing
        physical-page sequence; drops entries that can't be placed.
        """
        skip_pages: set[int] = {contents_idx}

        all_candidates: list[tuple[int, str, list[tuple[int, float]]]] = []
        for level, title, _ in classified:
            cands = cls._search_title(page_markdown, title, skip_pages)
            all_candidates.append((level, title, cands))

        out: list[tuple[int, str, int]] = []
        last_page = 0
        for level, title, cands in all_candidates:
            chosen: int | None = None
            for page, _score in cands:
                if page > last_page:
                    chosen = page
                    break
            if chosen is None:
                log.warning(
                    "printed-toc: dropping %r (no heading match after page %d, %d candidates)",
                    title,
                    last_page,
                    len(cands),
                )
                continue
            out.append((level, title, chosen))
            last_page = chosen
        return out

    @classmethod
    def _search_title(
        cls, page_markdown: list[str], title: str, skip_pages: set[int]
    ) -> list[tuple[int, float]]:
        target = cls._norm_alnum(title)
        if len(target) < cls.MIN_TITLE_LENGTH:
            return []
        candidates: list[tuple[int, float]] = []
        for idx, page_md in enumerate(page_markdown):
            if idx in skip_pages:
                continue
            score = cls._page_heading_score(page_md, target)
            if score >= cls.HEADING_MATCH_THRESHOLD:
                candidates.append((idx + 1, score))
        candidates.sort(key=lambda x: (-x[1], x[0]))
        return candidates

    @classmethod
    def _page_heading_score(cls, page_md: str, target: str) -> float:
        """Best fuzzy-match score between `target` and any
        heading-shaped prefix of the page. Scores both individual head
        lines and concatenations of the first few lines, so a Part
        title that's split across two lines (Roman numeral, then
        title) still scores well against the joined target.
        """
        lines = [l.strip() for l in page_md.split("\n") if l.strip()][
            : cls.HEADING_LINES_PER_PAGE
        ]
        if not lines:
            return 0.0

        best = 0.0
        for line in lines:
            normalized = cls._norm_alnum(line)
            if not normalized:
                continue
            score = SequenceMatcher(None, normalized, target).ratio()
            if line.lstrip().startswith("#"):
                score += 0.05
            best = max(best, score)

        for n in (2, 3):
            if len(lines) < n:
                break
            concat = cls._norm_alnum(" ".join(lines[:n]))
            if concat:
                best = max(best, SequenceMatcher(None, concat, target).ratio())

        return min(best, 1.0)

    @staticmethod
    def _norm_alnum(text: str) -> str:
        return "".join(c.lower() for c in text if c.isalnum())

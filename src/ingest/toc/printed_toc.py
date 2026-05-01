"""Extract a TOC tree from the printed Contents page when no embedded TOC exists.

When `pymupdf.get_toc()` returns nothing, the table of contents is still
typically printed in the book itself, usually on a "Contents" page in
the front matter. This extractor:

    1. locates the Contents page in the first ~25 extracted-markdown pages
    2. parses its TOC entries — handling both the markdown-table layouts
       pymupdf4llm tends to produce for columnar TOCs and plain-text
       layouts where each entry is a line ending in a page number
    3. classifies entries by hierarchy ("Part X" -> branch, numbered
       chapters -> child of nearest preceding Part, anything else ->
       top-level leaf)
    4. resolves printed page numbers to physical page numbers by
       searching the doc's per-page markdown for each title appearing as
       a heading near the top of a page (with multi-line concatenation
       so "I / THE SYMPTOM" matches "Part I The Symptom")

Returns a list of `TocEntry` rows (level, title, 1-indexed page) —
the same flat shape the embedded `pymupdf.get_toc()` produces, just
modeled. The tree builder consumes either source.

Resolution is deliberately strict: entries that can't be placed in a
monotonically increasing physical-page order are dropped (with a
warning). Dropping a real entry collapses its content into the previous
entry's range — undetectable, but no content is lost. Keeping a
mis-placed entry would corrupt the page-range math and lose actual text.
"""

from __future__ import annotations

import logging
import re
from difflib import SequenceMatcher

from src.ingest.models.toc import TocEntry

log = logging.getLogger(__name__)

CONTENTS_PAGE_SCAN_LIMIT = 25
CONTENTS_HEADING_THRESHOLD = 0.85
HEADING_MATCH_THRESHOLD = 0.75
MIN_TITLE_LENGTH = 4
HEADING_LINES_PER_PAGE = 5
MIN_TABLE_ROWS = 5

_PART_PATTERN = re.compile(r"^Part\s+[IVXLC0-9]+\b", re.IGNORECASE)
_CHAPTER_PATTERN = re.compile(r"^\d+\s+\S")

# Matches "title ... pagenum" with leader dots, multiple spaces, or a
# single space before a Roman or Arabic numeral at end of line.
_TRAILING_NUM_PATTERN = re.compile(
    r"^(.*?)(?:\s*\.{2,}\s*|\s{2,}|\s+)([ivxlcdmIVXLCDM]+|\d+)\s*$"
)

_CONTENTS_VARIANTS = ("contents", "table of contents")


class PrintedTocExtractor:
    def __init__(self, page_markdown: list[str]):
        self.page_markdown = page_markdown
        self._contents_idx: int | None = None

    def extract(self) -> list[TocEntry] | None:
        self._contents_idx = self._find_contents_page()
        if self._contents_idx is None:
            log.info(
                "printed-toc: no Contents page in first %d pages",
                CONTENTS_PAGE_SCAN_LIMIT,
            )
            return None
        log.info(
            "printed-toc: found Contents page at physical page %d",
            self._contents_idx + 1,
        )

        raw = self._parse_contents_page(self._contents_idx)
        if len(raw) < 2:
            log.info("printed-toc: only %d entries parsed, giving up", len(raw))
            return None

        classified = self._classify(raw)
        resolved = self._resolve_pages(classified)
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

    # --- step 1: find the Contents page ---------------------------------

    def _find_contents_page(self) -> int | None:
        for idx, md in enumerate(self.page_markdown[:CONTENTS_PAGE_SCAN_LIMIT]):
            if self._looks_like_contents_page(md):
                return idx
        return None

    @staticmethod
    def _looks_like_contents_page(md: str) -> bool:
        first_lines = [
            l.strip().lstrip("#").strip() for l in md.split("\n") if l.strip()
        ][:5]
        for line in first_lines:
            normalized = _normalize(line)
            if not normalized:
                continue
            for variant in _CONTENTS_VARIANTS:
                score = SequenceMatcher(None, normalized, _normalize(variant)).ratio()
                if score >= CONTENTS_HEADING_THRESHOLD:
                    return True
        return False

    # --- step 2: parse entries from the Contents page -------------------

    def _parse_contents_page(self, idx: int) -> list[tuple[str, str | None]]:
        md = self.page_markdown[idx]
        lines = md.split("\n")
        table_lines = [l for l in lines if l.strip().startswith("|")]
        if len(table_lines) >= MIN_TABLE_ROWS:
            return self._merge_rows(self._parse_table_layout(table_lines))
        return self._merge_rows(self._parse_plain_layout(lines))

    @staticmethod
    def _parse_table_layout(lines: list[str]) -> list[tuple[str, str, str]]:
        """pymupdf4llm renders columnar TOCs as markdown tables.

        Rows look like `|prefix|title|pagenum|` (3 cells). Some rows have
        empty cells (`||title|pagenum|`, `|prefix|title||`) — those carry
        the same hierarchy info, just with one column blank.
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

    @staticmethod
    def _parse_plain_layout(lines: list[str]) -> list[tuple[str, str, str]]:
        rows: list[tuple[str, str, str]] = []
        contents_normalized = {_normalize(v) for v in _CONTENTS_VARIANTS}
        for raw in lines:
            line = raw.strip().lstrip("#").strip()
            if not line or _normalize(line) in contents_normalized:
                continue
            m = _TRAILING_NUM_PATTERN.match(line)
            if m:
                title = m.group(1).strip().rstrip(".").strip()
                pagenum = m.group(2)
                rows.append(("", title, pagenum))
            else:
                rows.append(("", line, ""))
        return rows

    @staticmethod
    def _merge_rows(rows: list[tuple[str, str, str]]) -> list[tuple[str, str | None]]:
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
                f"{cur_prefix} {cur_title}".strip() if cur_prefix else cur_title.strip()
            )
            if full and len(full) >= MIN_TITLE_LENGTH:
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
                cur_title = f"{cur_title} {title}".strip() if cur_title else title

            if pagenum:
                finalize(pagenum)

        if cur_title:
            finalize(None)
        return out

    # --- step 3: classify hierarchy -------------------------------------

    @staticmethod
    def _classify(
        raw: list[tuple[str, str | None]],
    ) -> list[tuple[int, str, str | None]]:
        out: list[tuple[int, str, str | None]] = []
        in_part = False
        for title, pagenum in raw:
            if _PART_PATTERN.match(title):
                level = 1
                in_part = True
            elif _CHAPTER_PATTERN.match(title) and in_part:
                level = 2
            else:
                level = 1
                in_part = False
            out.append((level, title, pagenum))
        return out

    # --- step 4: resolve to physical pages -------------------------------

    def _resolve_pages(
        self, classified: list[tuple[int, str, str | None]]
    ) -> list[tuple[int, str, int]]:
        """For each entry, search the doc for its title and assign the
        physical page where it appears as a heading.

        Picks the best candidate that yields a monotonically increasing
        physical-page sequence; drops entries that can't be placed.
        """
        skip_pages: set[int] = (
            {self._contents_idx} if self._contents_idx is not None else set()
        )

        all_candidates: list[tuple[int, str, list[tuple[int, float]]]] = []
        for level, title, _ in classified:
            cands = self._search_title(title, skip_pages)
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

    def _search_title(
        self, title: str, skip_pages: set[int]
    ) -> list[tuple[int, float]]:
        """Pages where `title` appears as a heading, sorted by score desc, page asc."""
        target = _normalize(title)
        if len(target) < MIN_TITLE_LENGTH:
            return []
        candidates: list[tuple[int, float]] = []
        for idx, page_md in enumerate(self.page_markdown):
            if idx in skip_pages:
                continue
            score = self._page_heading_score(page_md, target)
            if score >= HEADING_MATCH_THRESHOLD:
                candidates.append((idx + 1, score))
        candidates.sort(key=lambda x: (-x[1], x[0]))
        return candidates

    @staticmethod
    def _page_heading_score(page_md: str, target: str) -> float:
        """Best fuzzy-match score between `target` and any heading-shaped
        prefix of the page.

        Scores both individual head lines and concatenations of the first
        few lines, so a Part title that's split across two lines (Roman
        numeral, then title) still scores well against the joined target.
        """
        lines = [l.strip() for l in page_md.split("\n") if l.strip()][
            :HEADING_LINES_PER_PAGE
        ]
        if not lines:
            return 0.0

        best = 0.0
        for line in lines:
            normalized = _normalize(line)
            if not normalized:
                continue
            score = SequenceMatcher(None, normalized, target).ratio()
            if line.lstrip().startswith("#"):
                score += 0.05
            best = max(best, score)

        for n in (2, 3):
            if len(lines) < n:
                break
            concat = _normalize(" ".join(lines[:n]))
            if concat:
                best = max(best, SequenceMatcher(None, concat, target).ratio())

        return min(best, 1.0)


def _normalize(text: str) -> str:
    return "".join(c.lower() for c in text if c.isalnum())

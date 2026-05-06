"""Stage 4 of ingest: assemble the populated `Book` from the schema.

`BookAssembler` walks the empty container skeleton produced by
`BookStructurer`. Any container that comes in empty (no children, no
paragraphs) is a TOC-leaf — `_LeafExpander` either:

  - subdivides it: children are detector-derived sub-containers
    carrying their own paragraphs; the leaf becomes an internal node.
  - keeps it as a leaf: its own page range becomes a flat list of
    `Paragraph`s assigned to `paragraphs`.

Then `BookAssembler` wraps the populated containers as a `Book`.

Helper classes (all private to this file):

  - `_LeafExpander`      : tree walk that fills TOC-leaves; holds
                           per-document state (markdown, headings,
                           book title) and dispatches to the detector
                           and slicer.
  - `_LeafDetector`      : finds heading-bounded subdivisions inside a
                           leaf (structural section-headers + all-caps
                           fallback, filtered against running headers
                           and ancestor titles).
  - `_LeafSlicer`        : turns heading positions into per-leaf
                           streams of (page_number, block_text) pairs
                           via fuzzy heading matching + page-offset
                           map.
  - `_ParagraphAssembler`: takes a per-leaf block stream, merges
                           cross-page continuations, and materializes
                           `Paragraph` objects with id, container_id,
                           and start/end page attribution.

Entry point: `BookAssembler(book_id, title).assemble(skeleton, cleaned, extracted)`.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from difflib import SequenceMatcher

from src.ingest.models import (
    Book,
    CleanedPageMarkdown,
    Container,
    ExtractedDocument,
    Id,
    PageHeading,
    Paragraph,
)
from src.misc import timer

log = logging.getLogger(__name__)


class BookAssembler:
    """Apply the schema to markdown and produce the populated `Book`."""

    def __init__(self, book_id: str, title: str):
        self.book_id = book_id
        self.title = title

    @timer
    def assemble(
        self,
        skeleton: list[Container],
        cleaned: CleanedPageMarkdown,
        extracted: ExtractedDocument,
    ) -> Book:
        _LeafExpander(
            page_markdown=cleaned.pages,
            page_headings=[p.headings for p in extracted.pages],
            book_title=self.title,
        ).expand(skeleton)
        return Book(
            id=self.book_id,
            title=self.title,
            page_count=extracted.page_count,
            containers=skeleton,
        )


class _LeafExpander:
    """Walk a Container tree, filling every TOC-leaf via the detector
    and slicer. Holds per-document state so the recursive walk doesn't
    have to thread it through every call.
    """

    def __init__(
        self,
        page_markdown: list[str],
        page_headings: list[list[PageHeading]],
        book_title: str,
    ):
        self.page_markdown = page_markdown
        self.detector = _LeafDetector(
            page_markdown=page_markdown,
            page_headings=page_headings,
            book_title=book_title,
        )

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
        sub_skeletons = self.detector.detect(
            container, ancestor_titles=ancestor_titles
        )
        container_pages = self.page_markdown[
            container.start_page : container.end_page + 1
        ]

        if sub_skeletons:
            # Assign final ids, parent_id, and book_id BEFORE slicing
            # so the paragraphs we build can reference each sub-leaf's
            # final container_id.
            sub_with_ids = [
                skel.model_copy(
                    update={
                        "id": Id.hash(container.id, "container", idx),
                        "parent_id": container.id,
                        "book_id": container.book_id,
                    }
                )
                for idx, skel in enumerate(sub_skeletons)
            ]
            per_leaf_paragraphs = _LeafSlicer.slice(
                sub_with_ids, container, container_pages
            )
            container.children = [
                sub.model_copy(update={"paragraphs": paragraphs})
                for sub, paragraphs in zip(sub_with_ids, per_leaf_paragraphs)
            ]
            return

        container.paragraphs = _LeafSlicer.slice(
            [container], container, container_pages
        )[0]


class _LeafDetector:
    """Detect heading-bounded subdivisions inside a TOC leaf.

    When the TOC bottoms out at a coarse level (e.g. one entry per
    chapter in a long chapter), in-text section headings still divide
    the content meaningfully. This detector pulls heading candidates
    from two sources:

      1. structural `section-header` boxes from pymupdf4llm's layout
         pipeline. Reliable when font-size classification works — no
         regex over markdown text.
      2. an all-caps text fallback for books where the layout pipeline
         didn't tag the headings (no font-size jump). Runs on the
         cleaned per-page markdown, ignoring lines that already start
         with `#` (those are owned by the structural path).

    Either way, candidates pass through a running-header filter so we
    don't mistake repeated chapter-title or book-title bands for
    sub-sections. The filter compares each candidate against the
    titles of the container itself and all its ancestors (plus the
    book title) via three checks — exact token overlap,
    single-fragment overlap, and fuzzy whole-norm match — with a
    frequency-based backstop for OCR-mangled repeats.

    `detect` returns an empty list when the container is too small to
    bother or when no useful subdivisions survive filtering — the
    caller treats that container as itself the leaf.
    """

    RUNNING_HEADER_RATIO = 0.05
    MIN_RUNNING_HEADER_HITS = 3
    MIN_PAGES_FOR_DETECTION = 5
    HEADER_TOKEN_OVERLAP = 0.4
    # Fuzzy comparison of a candidate's full normalized form against an
    # ancestor title's full normalized form. Catches OCR variants of
    # short titles like "Che Vuoi?" — "'CHE VUO/?'" and "'CHE VUDI?'"
    # both fuzzy-match "chevuoi" but share no significant (≥4 char)
    # tokens with it, so the token-overlap check below misses them.
    HEADER_FUZZY_THRESHOLD = 0.75
    HEADER_FUZZY_MIN_LEN = 5

    # All-caps heading rule (used when the layout pipeline didn't tag
    # the heading as a section-header box).
    ALL_CAPS_MIN_LEN = 10
    ALL_CAPS_MAX_LEN = 100
    ALL_CAPS_RATIO = 0.85
    ALL_CAPS_MIN_BODY_LEN = 4

    # Strip "Chapter 1 -", "Part I -", "Interlude 4 -",
    # "Introduction:", "Conclusion:" off a TOC title so what remains
    # is the actual title text the running header echoes.
    _TOC_PREFIX_RE = re.compile(
        r"^\s*(?:chapter|part|interlude|introduction|conclusion)"
        r"[\s\d\.IVXLC]*[-–—:.]?\s*",
        flags=re.IGNORECASE,
    )

    # Lines that are nothing but a chapter/part/interlude marker
    # (e.g. "C HAP TER 1", "INTE R L U DE 4") — once stripped of
    # non-word chars they're "chapter1"-like.
    _CHAPTER_MARKER_RE = re.compile(r"^(chapter|part|interlude)\d*$")

    def __init__(
        self,
        page_markdown: list[str],
        page_headings: list[list[PageHeading]],
        book_title: str,
    ):
        self.page_markdown = page_markdown
        self.page_headings = page_headings
        self.book_title = book_title
        self.book_tokens = self._significant_tokens(book_title)

    def detect(
        self, container: Container, ancestor_titles: list[str]
    ) -> list[Container]:
        span = container.end_page - container.start_page + 1
        if span < self.MIN_PAGES_FOR_DETECTION:
            return []

        header_token_sets = [self.book_tokens]
        header_norms: list[str] = []
        book_norm = self._norm_alpha(self.book_title)
        if book_norm:
            header_norms.append(book_norm)
        for title in [*ancestor_titles, container.title]:
            stripped = self._strip_toc_prefix(title)
            tokens = self._significant_tokens(stripped)
            if tokens:
                header_token_sets.append(tokens)
            norm = self._norm_alpha(stripped)
            if norm:
                header_norms.append(norm)

        candidates: list[tuple[int, str]] = []
        seen: set[tuple[int, str]] = set()

        def add_candidate(pno: int, text: str) -> None:
            key = (pno, self._norm_alpha(text))
            if not key[1] or key in seen:
                return
            seen.add(key)
            if self._is_running_header_like(
                text, header_token_sets, header_norms
            ):
                return
            candidates.append((pno, text))

        for pno in range(container.start_page, container.end_page + 1):
            # Structural section-headers from the layout pipeline.
            for heading in self.page_headings[pno]:
                if heading.level == 2:
                    add_candidate(pno, heading.text)

            # All-caps fallback in markdown text. Skips lines starting
            # with `#` since those are owned by the structural path.
            for raw in self.page_markdown[pno].split("\n"):
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                heading = self._all_caps_heading(line)
                if heading is not None:
                    add_candidate(pno, heading)

        if not candidates:
            return []

        # Frequency backstop: anything still appearing on many pages
        # of the container is almost certainly a running header the
        # token filter missed.
        counts = Counter(self._norm_alpha(text) for _, text in candidates)
        threshold = max(
            self.MIN_RUNNING_HEADER_HITS,
            int(self.RUNNING_HEADER_RATIO * span),
        )
        suspect = {norm for norm, count in counts.items() if count >= threshold}

        headings: list[tuple[int, str]] = []
        last_norm: str | None = None
        for pno, text in candidates:
            norm = self._norm_alpha(text)
            if norm in suspect or norm == last_norm:
                continue
            headings.append((pno, text))
            last_norm = norm

        # A single detected heading isn't a useful subdivision — it
        # just means the container has one section that spans the
        # whole range, which is what the leaf already represents.
        if len(headings) < 2:
            return []

        skeletons: list[Container] = []
        for i, (pno, text) in enumerate(headings):
            start = container.start_page if i == 0 else pno
            end = (
                headings[i + 1][0] - 1
                if i + 1 < len(headings)
                else container.end_page
            )
            skeletons.append(
                Container(
                    book_id=container.book_id,
                    title=text,
                    start_page=start,
                    end_page=max(start, end),
                )
            )
        return skeletons

    @classmethod
    def _all_caps_heading(cls, line: str) -> str | None:
        """Return `line` if it looks like an all-caps heading, else None."""
        if not (cls.ALL_CAPS_MIN_LEN <= len(line) <= cls.ALL_CAPS_MAX_LEN):
            return None
        if len(line.split()) < 2:
            return None
        letters = [c for c in line if c.isalpha()]
        if len(letters) < cls.ALL_CAPS_MIN_BODY_LEN + 2:
            return None
        upper = sum(1 for c in letters if c.isupper())
        if upper / len(letters) >= cls.ALL_CAPS_RATIO:
            return line
        return None

    @classmethod
    def _is_running_header_like(
        cls,
        line: str,
        header_token_sets: list[set[str]],
        header_norms: list[str],
    ) -> bool:
        if cls._is_chapter_marker(line):
            return True
        norm = cls._norm_alpha(line)

        # Fuzzy whole-norm match handles short titles whose only
        # signal is the title word itself ("Che Vuoi?" → norm
        # "chevuoi"), where OCR variants like "chevuo" / "chevudi" /
        # "chevuoi" share no ≥4-char tokens with the title but
        # fuzzy-match it strongly.
        if len(norm) >= cls.HEADER_FUZZY_MIN_LEN:
            for header_norm in header_norms:
                if (
                    len(header_norm) >= cls.HEADER_FUZZY_MIN_LEN
                    and SequenceMatcher(None, norm, header_norm).ratio()
                    >= cls.HEADER_FUZZY_THRESHOLD
                ):
                    return True

        line_tokens = cls._significant_tokens(line)
        for header in header_token_sets:
            if not header:
                continue
            if line_tokens:
                shared = line_tokens & header
                if len(shared) / len(header) >= cls.HEADER_TOKEN_OVERLAP:
                    return True
                # Fragment of a multi-line running header: short
                # candidate whose every significant token comes from
                # the header.
                if len(line_tokens) <= 2 and shared == line_tokens:
                    return True
            # OCR-shred fallback: a long header token survives as a
            # substring of the line's alpha-only form even when
            # apostrophes shred it into garbage tokens
            # ("GE'LASSE'NHEIT").
            if len(line_tokens) <= 2 and any(
                len(t) >= 8 and t in norm for t in header
            ):
                return True
        return False

    @classmethod
    def _is_chapter_marker(cls, line: str) -> bool:
        norm = re.sub(r"\W", "", line).lower()
        return bool(cls._CHAPTER_MARKER_RE.match(norm))

    @classmethod
    def _strip_toc_prefix(cls, title: str) -> str:
        return cls._TOC_PREFIX_RE.sub("", title).strip(" \"'`“”‘’")

    @staticmethod
    def _significant_tokens(text: str) -> set[str]:
        return {w.lower() for w in re.findall(r"[A-Za-z]+", text) if len(w) >= 4}

    @staticmethod
    def _norm_alpha(text: str) -> str:
        return "".join(c.lower() for c in text if c.isalpha())


class _LeafSlicer:
    """Slice a container's joined markdown into per-leaf paragraph lists.

    The detector locates heading-bounded subdivisions inside a
    container; this class turns those heading positions into actual
    markdown content. We concatenate the container's pages into one
    blob, fuzzy-match each heading title against lines of that blob
    to get its character offset, then re-split each heading-bounded
    slice along page boundaries to recover (page_number, block_text)
    pairs — which feed `_ParagraphAssembler` for cross-page paragraph
    merging and final `Paragraph` materialization.

    Page-aligned slicing (the previous approach) produced overlap
    when a heading fell mid-page: the previous leaf dropped its tail
    and the next duplicated the same text.
    """

    HEADING_MATCH_THRESHOLD = 0.85

    # (page_number, start_offset, end_offset) within the container blob.
    PageOffset = tuple[int, int, int]

    @classmethod
    def slice(
        cls,
        skeletons: list[Container],
        container: Container,
        container_pages: list[str],
    ) -> list[list[Paragraph]]:
        """Per-leaf list of `Paragraph`s, parallel to `skeletons`.

        `skeletons` are the title/page-range Container objects produced
        by the detector (or a single-element list containing
        `container` itself when the caller wants the whole range as
        one block). Each skeleton must already carry its final `id` so
        the assembled paragraphs can reference it as `container_id`.
        """
        container_md = "\n\n".join(container_pages)
        page_map = cls._page_offset_map(container_pages, container.start_page)
        offsets = cls._heading_offsets(
            skeletons, container, container_pages, container_md
        )

        out: list[list[Paragraph]] = []
        for idx, skel in enumerate(skeletons):
            start = offsets[idx]
            end = (
                offsets[idx + 1] if idx + 1 < len(offsets) else len(container_md)
            )
            blocks = cls._collect_blocks(container_md, start, end, page_map)
            out.append(_ParagraphAssembler.assemble(blocks, container_id=skel.id))
        return out

    @classmethod
    def _heading_offsets(
        cls,
        skeletons: list[Container],
        container: Container,
        container_pages: list[str],
        container_md: str,
    ) -> list[int]:
        """Start offset of each leaf's heading within `container_md`.

        First leaf always starts at 0. Each subsequent heading is
        located by fuzzy-matching its title against lines of
        `container_md` (with a boost for markdown `#`-prefixed lines).
        When nothing clears the threshold, the page-boundary offset
        is used as a graceful fallback.
        """
        offsets: list[int] = [0]
        cursor = 0
        fallbacks = 0
        for skel in skeletons[1:]:
            pos = cls._find_heading_offset(container_md, skel.title, after=cursor)
            if pos is None:
                pos = cls._page_boundary_offset(
                    container_pages, skel.start_page - container.start_page
                )
                fallbacks += 1
            offsets.append(pos)
            nl = container_md.find("\n", pos)
            cursor = nl + 1 if nl != -1 else len(container_md)
        if fallbacks:
            log.warning(
                "fell back to page-boundary slice for %d/%d leaves in container %r",
                fallbacks,
                len(skeletons) - 1,
                container.title,
            )
        return offsets

    @classmethod
    def _page_offset_map(
        cls, container_pages: list[str], container_start_page: int
    ) -> list[PageOffset]:
        """For each page in the container, its page number and
        [start, end) offsets in the joined blob."""
        out: list[_LeafSlicer.PageOffset] = []
        cursor = 0
        for idx, page_md in enumerate(container_pages):
            out.append(
                (container_start_page + idx, cursor, cursor + len(page_md))
            )
            cursor += len(page_md) + 2  # +2 for the "\n\n" separator
        return out

    @classmethod
    def _collect_blocks(
        cls,
        blob: str,
        start: int,
        end: int,
        page_map: list[PageOffset],
    ) -> list[tuple[int, str]]:
        """For each page overlapping the [start, end) slice, split that
        page's contribution into blocks at blank-line boundaries and
        emit `(page_number, block_text)` pairs. Order matches the
        document order, so adjacent entries that cross a page boundary
        are visible to the assembler as candidates for cross-page merge.
        """
        out: list[tuple[int, str]] = []
        for page_num, p_start, p_end in page_map:
            if p_end <= start:
                continue
            if p_start >= end:
                break
            page_slice = blob[max(start, p_start) : min(end, p_end)].strip("\n")
            if not page_slice:
                continue
            for block in _ParagraphAssembler.BLANK_LINE_RE.split(page_slice):
                block = block.strip()
                if block:
                    out.append((page_num, block))
        return out

    @classmethod
    def _find_heading_offset(
        cls, blob: str, title: str, after: int
    ) -> int | None:
        target = cls._norm_alnum(title)
        if len(target) < 3:
            return None

        best_pos: int | None = None
        best_score = cls.HEADING_MATCH_THRESHOLD

        cursor = after
        while cursor < len(blob):
            line_end = blob.find("\n", cursor)
            if line_end == -1:
                line_end = len(blob)
            line = blob[cursor:line_end]
            candidate = cls._norm_alnum(line)
            if candidate:
                score = cls._similarity(candidate, target)
                if line.lstrip().startswith("#"):
                    score += 0.05
                if score > best_score:
                    best_score = score
                    best_pos = cursor
            cursor = line_end + 1
        return best_pos

    @staticmethod
    def _page_boundary_offset(container_pages: list[str], page_index: int) -> int:
        """Offset of page `page_index` within
        `"\\n\\n".join(container_pages)`."""
        if page_index <= 0:
            return 0
        page_index = min(page_index, len(container_pages))
        return sum(len(p) for p in container_pages[:page_index]) + 2 * page_index

    @staticmethod
    def _norm_alnum(text: str) -> str:
        return "".join(c.lower() for c in text if c.isalnum())

    @staticmethod
    def _similarity(a: str, b: str) -> float:
        if a == b:
            return 1.0
        if b in a:
            return 0.95
        return SequenceMatcher(None, a, b).ratio()


class _ParagraphAssembler:
    """Assemble `Paragraph`s from a per-leaf block stream, merging
    cross-page (and same-page) paragraph continuations.

    Input is a list of `(page_number, block_text)` pairs in document
    order, where each block came from one `\\n\\n`-separated unit of
    rendered markdown. Pymupdf4llm produces one layout box per visual
    region per page, so a paragraph that visually spans pages arrives
    here as two separate blocks on consecutive pages — without
    merging, those would become two `Paragraph`s, splitting a single
    sentence in two. The merge heuristic catches these.

    Merge rule (both must hold for adjacency to merge):

      - Both blocks are prose — neither starts with a markdown
        prefix that marks a non-prose unit (`#` heading, `-` list,
        `>` blockquote/footnote, `|` table).
      - Either:
          * the previous block ends with `-` and the next block
            starts with a letter (cross-page hyphenation), OR
          * the previous block does NOT end with terminal
            punctuation, AND the next block starts with a lowercase
            letter (sentence continuation).

    Joining: hyphenation drops the `-`; otherwise the join inserts a
    single space.

    Page attribution: each merged paragraph keeps the first source
    block's page as `start_page` and the last merged block's page as
    `end_page`.
    """

    BLANK_LINE_RE = re.compile(r"\n\s*\n")

    _TERMINAL_PUNCT = frozenset(".!?\"')]:;”’")

    @classmethod
    def assemble(
        cls,
        blocks_with_pages: list[tuple[int, str]],
        container_id: str,
    ) -> list[Paragraph]:
        # Each entry: (start_page, end_page, text).
        merged: list[tuple[int, int, str]] = []
        for page_num, block in blocks_with_pages:
            if merged and cls._should_merge(merged[-1][2], block):
                start_p, _, prev_text = merged[-1]
                merged[-1] = (start_p, page_num, cls._join(prev_text, block))
            else:
                merged.append((page_num, page_num, block))

        return [
            Paragraph(
                id=Id.hash(container_id, "paragraph", i),
                container_id=container_id,
                text=text,
                start_page=start_p,
                end_page=end_p,
                position=i,
            )
            for i, (start_p, end_p, text) in enumerate(merged)
        ]

    @classmethod
    def _should_merge(cls, prev: str, nxt: str) -> bool:
        if not cls._is_prose(prev) or not cls._is_prose(nxt):
            return False
        if prev.endswith("-") and nxt and nxt[0].isalpha():
            return True
        if prev and prev[-1] in cls._TERMINAL_PUNCT:
            return False
        if not nxt or not nxt[0].islower():
            return False
        return True

    @staticmethod
    def _is_prose(block: str) -> bool:
        if not block:
            return False
        first = block[0]
        if first in "#>|":
            return False
        if first == "-" and len(block) > 1 and block[1] == " ":
            return False
        return True

    @staticmethod
    def _join(prev: str, nxt: str) -> str:
        if prev.endswith("-") and nxt and nxt[0].isalpha():
            return prev[:-1] + nxt
        return prev + " " + nxt

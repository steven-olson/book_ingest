"""Detect heading-bounded subdivisions inside a TOC leaf.

When the TOC bottoms out at a coarse level (e.g. one entry per chapter
in a long chapter), in-text section headings still divide the content
meaningfully. This detector pulls heading candidates from two sources:

    1. structural `section-header` boxes from pymupdf4llm's layout
       pipeline. Reliable when font-size classification works — no
       regex over markdown text.
    2. an all-caps text fallback for books where the layout pipeline
       didn't tag the headings (no font-size jump). Runs on the cleaned
       per-page markdown, ignoring lines that already start with `#`
       (those are owned by the structural path).

Either way, candidates pass through a running-header filter so we don't
mistake repeated chapter-title or book-title bands for sub-sections.
The filter compares each candidate against the titles of the container
itself and all its ancestors (plus the book title) via three checks —
exact token overlap, single-fragment overlap, and fuzzy whole-norm
match — with a frequency-based backstop for OCR-mangled repeats.

`detect` returns an empty list when the container is too small to bother
or when no useful subdivisions survive filtering — the caller treats
that container as itself the leaf.
"""

from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher

from src.ingest.models import Container, PageHeading


class LeafDetector:
    RUNNING_HEADER_RATIO = 0.05
    MIN_RUNNING_HEADER_HITS = 3
    MIN_PAGES_FOR_DETECTION = 5
    HEADER_TOKEN_OVERLAP = 0.4
    # Fuzzy comparison of a candidate's full normalized form against an
    # ancestor title's full normalized form. Catches OCR variants of
    # short titles like "Che Vuoi?" — "'CHE VUO/?'" and "'CHE VUDI?'"
    # both fuzzy-match "chevuoi" but share no significant (≥4 char)
    # tokens with it, so the token-overlap check below misses them.
    # Threshold tuned to also catch OCR-mangled long titles (e.g. running
    # header "INTRODUCTION" against TOC-mangled "Intoducton").
    HEADER_FUZZY_THRESHOLD = 0.75
    HEADER_FUZZY_MIN_LEN = 5

    # All-caps heading rule (used when the layout pipeline didn't tag
    # the heading as a section-header box).
    ALL_CAPS_MIN_LEN = 10
    ALL_CAPS_MAX_LEN = 100
    ALL_CAPS_RATIO = 0.85
    ALL_CAPS_MIN_BODY_LEN = 4

    # Strip "Chapter 1 -", "Part I -", "Interlude 4 -", "Introduction:",
    # "Conclusion:" off a TOC title so what remains is the actual title text
    # the running header echoes.
    _TOC_PREFIX_RE = re.compile(
        r"^\s*(?:chapter|part|interlude|introduction|conclusion)"
        r"[\s\d\.IVXLC]*[-–—:.]?\s*",
        flags=re.IGNORECASE,
    )

    # Lines that are nothing but a chapter/part/interlude marker (e.g.
    # "C HAP TER 1", "INTE R L U DE 4") — once stripped of non-word chars
    # they're "chapter1"-like.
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
        """Return skeleton sub-containers (no pages set) for `container`.

        Empty list means "no useful subdivision found" — the caller
        should treat `container` itself as the leaf.
        """
        span = container.end_page - container.start_page + 1
        if span < self.MIN_PAGES_FOR_DETECTION:
            return []

        header_token_sets = [self.book_tokens]
        header_norms: list[str] = []
        book_norm = self._normalize(self.book_title)
        if book_norm:
            header_norms.append(book_norm)
        for title in [*ancestor_titles, container.title]:
            stripped = self._strip_toc_prefix(title)
            tokens = self._significant_tokens(stripped)
            if tokens:
                header_token_sets.append(tokens)
            norm = self._normalize(stripped)
            if norm:
                header_norms.append(norm)

        candidates: list[tuple[int, str]] = []
        seen: set[tuple[int, str]] = set()

        def add_candidate(pno: int, text: str) -> None:
            key = (pno, self._normalize(text))
            if not key[1] or key in seen:
                return
            seen.add(key)
            if self._is_running_header_like(text, header_token_sets, header_norms):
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

        # Frequency backstop: anything still appearing on many pages of the
        # container is almost certainly a running header the token filter missed.
        counts = Counter(self._normalize(text) for _, text in candidates)
        threshold = max(
            self.MIN_RUNNING_HEADER_HITS, int(self.RUNNING_HEADER_RATIO * span)
        )
        suspect = {norm for norm, count in counts.items() if count >= threshold}

        headings: list[tuple[int, str]] = []
        last_norm: str | None = None
        for pno, text in candidates:
            norm = self._normalize(text)
            if norm in suspect or norm == last_norm:
                continue
            headings.append((pno, text))
            last_norm = norm

        # A single detected heading isn't a useful subdivision — it just
        # means the container has one section that spans the whole range,
        # which is what the leaf already represents.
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
                Container(title=text, start_page=start, end_page=max(start, end))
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
        norm = cls._normalize(line)

        # Fuzzy whole-norm match handles short titles whose only signal
        # is the title word itself ("Che Vuoi?" → norm "chevuoi"), where
        # OCR variants like "chevuo" / "chevudi" / "chevuoi" share no
        # ≥4-char tokens with the title but fuzzy-match it strongly.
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
                # Fragment of a multi-line running header: short candidate
                # whose every significant token comes from the header (e.g.
                # "AND GELASSENHEIT" bleeding off "STRUGGLE ... AND
                # GELASSENHEIT").
                if len(line_tokens) <= 2 and shared == line_tokens:
                    return True
            # OCR-shred fallback: a long header token survives as a substring
            # of the line's alpha-only form even when apostrophes shred it
            # into garbage tokens ("GE'LASSE'NHEIT").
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
    def _normalize(text: str) -> str:
        return "".join(c.lower() for c in text if c.isalpha())

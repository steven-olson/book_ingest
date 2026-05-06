"""Slice a container's joined markdown into per-leaf, per-page blocks.

The detector locates heading-bounded subdivisions inside a container;
this module turns those heading positions into actual markdown content.
We concatenate the container's pages into one blob, fuzzy-match each
heading title against lines of that blob to get its character offset,
then re-split each heading-bounded slice along page boundaries — so
consecutive leaves meet exactly and each leaf's pages carry their
original page numbers.

Page-aligned slicing (the previous approach) produced overlap when a
heading fell mid-page: the previous leaf dropped its tail and the next
duplicated the same text.
"""

from __future__ import annotations

import logging
from difflib import SequenceMatcher

from src.ingest.markdown.paragraph_splitter import ParagraphSplitter
from src.ingest.models import Container, ContainerPage

log = logging.getLogger(__name__)

_HEADING_MATCH_THRESHOLD = 0.85

# (page_number, start_offset, end_offset) within the container blob.
PageOffset = tuple[int, int, int]


def slice_leaves(
    skeletons: list[Container],
    container: Container,
    container_pages: list[str],
    paragraph_splitter: ParagraphSplitter,
) -> list[list[ContainerPage]]:
    """Per-leaf list of `ContainerPage`s, parallel to `skeletons`.

    `skeletons` are the title/page-range Container objects produced by
    the detector (or a single-element list containing `container` itself
    when the caller wants the whole range as one block). `container_pages`
    is the markdown for each page in the container's range (already
    extracted and cleaned).
    """
    container_md = "\n\n".join(container_pages)
    page_map = _page_offset_map(container_pages, container.start_page)
    offsets = _heading_offsets(skeletons, container, container_pages, container_md)

    out: list[list[ContainerPage]] = []
    for idx, _ in enumerate(skeletons):
        start = offsets[idx]
        end = offsets[idx + 1] if idx + 1 < len(offsets) else len(container_md)
        out.append(
            _slice_into_pages(
                container_md, start, end, page_map, paragraph_splitter
            )
        )
    return out


def _heading_offsets(
    skeletons: list[Container],
    container: Container,
    container_pages: list[str],
    container_md: str,
) -> list[int]:
    """Start offset of each leaf's heading within `container_md`.

    First leaf always starts at 0. Each subsequent heading is located by
    fuzzy-matching its title against lines of `container_md` (with a
    boost for markdown `#`-prefixed lines). When nothing clears the
    threshold, the page-boundary offset is used as a graceful fallback.
    """
    offsets: list[int] = [0]
    cursor = 0
    fallbacks = 0
    for skel in skeletons[1:]:
        pos = _find_heading_offset(container_md, skel.title, after=cursor)
        if pos is None:
            pos = _page_boundary_offset(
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


def _page_offset_map(
    container_pages: list[str], container_start_page: int
) -> list[PageOffset]:
    """For each page in the container, its page number and [start, end) offsets in the joined blob."""
    out: list[PageOffset] = []
    cursor = 0
    for idx, page_md in enumerate(container_pages):
        out.append((container_start_page + idx, cursor, cursor + len(page_md)))
        cursor += len(page_md) + 2  # +2 for the "\n\n" separator
    return out


def _slice_into_pages(
    blob: str,
    start: int,
    end: int,
    page_map: list[PageOffset],
    paragraph_splitter: ParagraphSplitter,
) -> list[ContainerPage]:
    out: list[ContainerPage] = []
    for page_num, p_start, p_end in page_map:
        if p_end <= start:
            continue
        if p_start >= end:
            break
        text = blob[max(start, p_start) : min(end, p_end)].strip("\n")
        if text:
            out.append(
                ContainerPage(
                    page=page_num,
                    paragraphs=paragraph_splitter.split(text),
                )
            )
    return out


def _find_heading_offset(blob: str, title: str, after: int) -> int | None:
    target = _normalize(title)
    if len(target) < 3:
        return None

    best_pos: int | None = None
    best_score = _HEADING_MATCH_THRESHOLD

    cursor = after
    while cursor < len(blob):
        line_end = blob.find("\n", cursor)
        if line_end == -1:
            line_end = len(blob)
        line = blob[cursor:line_end]
        candidate = _normalize(line)
        if candidate:
            score = _similarity(candidate, target)
            if line.lstrip().startswith("#"):
                score += 0.05
            if score > best_score:
                best_score = score
                best_pos = cursor
        cursor = line_end + 1
    return best_pos


def _page_boundary_offset(container_pages: list[str], page_index: int) -> int:
    """Offset of page `page_index` within `"\\n\\n".join(container_pages)`."""
    if page_index <= 0:
        return 0
    page_index = min(page_index, len(container_pages))
    return sum(len(p) for p in container_pages[:page_index]) + 2 * page_index


def _normalize(text: str) -> str:
    return "".join(c.lower() for c in text if c.isalnum())


def _similarity(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if b in a:
        return 0.95
    return SequenceMatcher(None, a, b).ratio()

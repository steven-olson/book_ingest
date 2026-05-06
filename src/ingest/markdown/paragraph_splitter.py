"""Split page-level markdown into discrete paragraphs.

The bottom of the data hierarchy:

    Book → Container → ContainerPage → Paragraph

Paragraphs are produced from a `ContainerPage`'s page-level markdown
text. v1 strategy: split on blank-line boundaries. Each surviving
block becomes one Paragraph — multi-line content (table rows,
bulleted lists, multi-line headings) stays intact rather than getting
fragmented. The renderer (`src.ingest.markdown.renderer`) emits
`\\n\\n` between every box, so block boundaries are reliable.

The strategy is encapsulated as a class so it can be replaced or
subclassed without touching slicers or the pipeline. Future
strategies might split by sentence, by semantic chunk, or by a
language model's own segmentation — `ParagraphSplitter.split` is
the single seam.
"""

from __future__ import annotations

import re

from src.ingest.models.paragraph import Paragraph

_BLANK_LINE_RE = re.compile(r"\n\s*\n")


class ParagraphSplitter:
    """Convert markdown text into a list of `Paragraph`s.

    v1 implementation: blank-line-separated blocks, with whitespace
    stripped. Empty blocks are dropped.
    """

    def split(self, markdown: str) -> list[Paragraph]:
        if not markdown:
            return []
        blocks = _BLANK_LINE_RE.split(markdown)
        return [
            Paragraph(text=text)
            for block in blocks
            for text in [block.strip()]
            if text
        ]


# Module-level default for callers that just want the standard splitter.
default_splitter = ParagraphSplitter()

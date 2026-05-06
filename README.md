# book-ingest

Parse a PDF book into a typed `Book` tree — TOC structure, per-page
markdown, leaf-level subdivisions detected from in-text headings —
and browse the result in a Textual UI.

## Quickstart

```bash
# Install (uses uv for env management)
uv sync

# Drop a PDF into pdfs/, then launch the UI
uv run python -m src
```

The UI flow: PDF list → loading screen while ingest runs → tree
browser of containers, with the selected container's page markdown
rendered on the right. `q` or `escape` walks back up the screens.

You can also drive the ingest directly from Python:

```python
from src.ingest import PdfIngestOrchestrator

book = PdfIngestOrchestrator("pdfs/my_book.pdf").run()
# book.containers is a tree of Container objects.
# Leaves carry ContainerPage(page, markdown) entries.
```

## What you get

A `Book` is a tree of `Container`s plus identifying metadata. Each
container has a deterministic hash id (so re-ingesting the same PDF
yields the same ids), a page range, and either:

- **`children`** — sub-containers from the PDF's TOC (or, for TOC
  leaves long enough to subdivide, from in-text heading detection)
- **`pages`** — `ContainerPage(page, markdown)` blocks, one per page

A leaf has `pages` and no `children`; an internal container has
`children` and no `pages`.

## Pipeline

`PdfIngestOrchestrator.run` is a thin orchestrator. Each step is a one-line
call to a focused single-purpose unit:

```
1.  open the PDF                          -> pymupdf
2.  extract per-page markdown + headings  -> markdown.MarkdownExtractor
3.  clean per-page markdown               -> markdown.MarkdownCleaner
4.  pick a TOC source                     -> doc.get_toc / PrintedTocExtractor
5.  build the TocNode tree                -> toc.TocTreeBuilder
6.  build the Container tree skeleton     -> assembly.ContainerSkeletonBuilder
7.  fill TOC-leaves with detected slices  -> assembly.LeafExpander
8.  wrap as a Book                        -> models.Book
9.  close the PDF
```

The extraction step splits further: `PdfParser` calls
`pymupdf4llm.helpers.utils` utilities (layout analysis, reading
order, table recognition) but owns the orchestration; `render_document`
walks the resulting `LayoutBox`es into per-page markdown plus
structural `PageHeading` info — no regex over markdown for headings.

## Project layout

```
src/
├── __main__.py             # default entry: launches the Textual UI
├── ingest/
│   ├── pipeline.py         # PdfIngestOrchestrator (the orchestrator)
│   ├── models/             # pydantic models + parser internals
│   │   ├── book.py         # Book
│   │   ├── container.py    # Container, ContainerPage
│   │   ├── extraction.py   # ParsedDocument, PageLayout, LayoutBox,
│   │   │                   # PageHeading, ExtractedPage, ExtractedDocument
│   │   ├── pages.py        # CleanedPageMarkdown
│   │   └── toc.py          # TocEntry, TocNode
│   ├── markdown/
│   │   ├── parser.py       # PdfParser — per-page layout extraction
│   │   ├── renderer.py     # render_document — LayoutBox → markdown
│   │   ├── markdown_extractor.py  # thin façade (parse + render)
│   │   └── markdown_cleaner.py    # tiered OCR/PDF artifact cleanup
│   ├── toc/
│   │   ├── parser.py       # TocTreeBuilder
│   │   └── printed_toc.py  # PrintedTocExtractor (printed Contents page)
│   └── assembly/
│       ├── skeleton_builder.py  # TocNode tree → Container tree
│       ├── leaf_detection.py    # in-text section-header detector
│       └── leaf_expander.py     # fill TOC-leaves with detected slices
└── ui_textual/
    ├── app.py              # BookIngestApp
    ├── pdf_list.py         # PdfListScreen
    ├── ingesting.py        # IngestingScreen (thread worker)
    ├── book.py             # BookScreen (tree + markdown viewer)
    └── styles.tcss
```

## Dependencies

- `pymupdf` + `pymupdf4llm` — PDF parsing and layout analysis. We use
  pymupdf4llm's utility functions (`find_reading_order`, table
  detection, line extraction) as black boxes; the per-page
  orchestration and markdown rendering are ours (`src/ingest/markdown/`).
- `pydantic` — data models.
- `wordfreq` — used by the cleaner's frequency-aware split/join repairs.
- `textual` — the UI.

## Notes

- TOC fallback: if a PDF has no embedded TOC, the pipeline parses the
  printed Contents page from extracted markdown.
- Leaf detection: TOC leaves long enough to contain section-header
  boxes get subdivided into per-section sub-containers, with their
  page content sliced at heading boundaries.
- Determinism: container ids are derived from
  `hash_id(parent_id, "container", position)` with the book id seeded
  from the file's content hash, so re-ingesting the same PDF
  produces identical ids.

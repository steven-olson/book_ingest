"""Thin wrapper: parse a PDF then render to ExtractedDocument.

Both halves live alongside in this directory — `parser.py` owns the
PdfParser, `renderer.py` owns `render_document`. This class is the
entry point the ingest pipeline calls.
"""

from __future__ import annotations

from pathlib import Path

from src.ingest.markdown.parser import PdfParser
from src.ingest.markdown.renderer import render_document
from src.ingest.models import ExtractedDocument


class MarkdownExtractor:
    def __init__(self, file_path: str | Path):
        self.file_path = file_path

    def extract(self) -> ExtractedDocument:
        return render_document(PdfParser(self.file_path).parse())

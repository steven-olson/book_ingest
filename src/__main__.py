"""CLI: `python -m src <pdf_path>` — ingest one PDF and print the Book."""

from __future__ import annotations

import argparse
import logging

from src.ingest import PdfIngestor


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(description="Ingest a single PDF into a Book.")
    parser.add_argument("pdf", help="Path to a PDF file.")
    args = parser.parse_args()

    book = PdfIngestor(args.pdf).run()
    print(repr(book))


if __name__ == "__main__":
    main()

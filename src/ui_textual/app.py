"""Top-level Textual app — orchestrates the screen flow."""

from __future__ import annotations

import logging
from pathlib import Path

from textual import work
from textual.app import App

from src.ui_textual.book import BookScreen
from src.ui_textual.ingesting import IngestingScreen
from src.ui_textual.pdf_list import PdfListScreen


def _default_pdfs_dir() -> Path:
    """`pdfs/` at the project root, computed from this file's location."""
    return Path(__file__).resolve().parent.parent.parent / "pdfs"


class BookIngestApp(App):
    """Loop: PDF list → ingest → book browser → back to list, until quit."""

    CSS_PATH = "styles.tcss"
    TITLE = "Book Ingest"

    def __init__(self, pdfs_dir: Path | None = None) -> None:
        super().__init__()
        self.pdfs_dir = pdfs_dir or _default_pdfs_dir()

    def on_mount(self) -> None:
        self._screen_loop()

    @work(exclusive=True)
    async def _screen_loop(self) -> None:
        while True:
            pdf_path = await self.push_screen_wait(PdfListScreen(self.pdfs_dir))
            if pdf_path is None:
                self.exit()
                return
            book = await self.push_screen_wait(IngestingScreen(pdf_path))
            if book is None:
                continue
            await self.push_screen_wait(BookScreen(book))


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        filename="ingest.log",
        filemode="w",
    )
    BookIngestApp().run()


if __name__ == "__main__":
    main()

"""PDF list screen — the entry point. Lists `pdfs/*.pdf` and dismisses
with the chosen Path (or `None` if the user quits)."""

from __future__ import annotations

from pathlib import Path

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Footer, Header, OptionList, Static
from textual.widgets.option_list import Option


class PdfListScreen(Screen[Path | None]):
    BINDINGS = [Binding("q", "quit_app", "Quit"), Binding("escape", "quit_app", "Quit")]

    def __init__(self, pdfs_dir: Path) -> None:
        super().__init__()
        self.pdfs_dir = pdfs_dir

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical(id="pdf-list-body"):
            yield Static(f"PDFs in {self.pdfs_dir}", id="pdf-list-header")
            yield OptionList(id="pdf-options")
        yield Footer()

    def on_mount(self) -> None:
        options = self.query_one("#pdf-options", OptionList)
        pdfs = sorted(self.pdfs_dir.glob("*.pdf"))
        if not pdfs:
            options.add_option(
                Option(f"No PDFs found in {self.pdfs_dir}", disabled=True)
            )
            return
        for path in pdfs:
            options.add_option(Option(path.name, id=str(path)))
        options.highlighted = 0
        options.focus()

    def on_option_list_option_selected(
        self, event: OptionList.OptionSelected
    ) -> None:
        if event.option.id is None:
            return
        self.dismiss(Path(event.option.id))

    def action_quit_app(self) -> None:
        self.dismiss(None)

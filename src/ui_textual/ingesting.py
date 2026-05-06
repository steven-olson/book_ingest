"""Ingesting screen — runs `PdfIngestOrchestrator.run()` in a thread worker so
the UI stays responsive. Dismisses with the resulting `Book` on success
or `None` on cancel/error."""

from __future__ import annotations

from pathlib import Path

from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Center, Middle, Vertical
from textual.screen import Screen
from textual.widgets import Footer, Header, LoadingIndicator, Static
from textual.worker import Worker, WorkerState

from src.ingest import Book, PdfIngestOrchestrator


class IngestingScreen(Screen[Book | None]):
    BINDINGS = [Binding("escape", "back", "Back")]

    def __init__(self, pdf_path: Path) -> None:
        super().__init__()
        self.pdf_path = pdf_path

    def compose(self) -> ComposeResult:
        yield Header()
        with Middle():
            with Center():
                with Vertical(id="ingest-body"):
                    yield LoadingIndicator(id="ingest-spinner")
                    yield Static(
                        f"Ingesting {self.pdf_path.name}…\n"
                        "(this can take 30+ seconds for a large book)",
                        id="ingest-status",
                    )
        yield Footer()

    def on_mount(self) -> None:
        self._ingest()

    @work(thread=True, exclusive=True)
    def _ingest(self) -> Book:
        return PdfIngestOrchestrator(self.pdf_path).run()

    @on(Worker.StateChanged)
    def _on_worker_state(self, event: Worker.StateChanged) -> None:
        if event.state == WorkerState.SUCCESS:
            self.dismiss(event.worker.result)
        elif event.state == WorkerState.ERROR:
            self.query_one("#ingest-spinner", LoadingIndicator).display = False
            err = event.worker.error
            label = (
                f"[red]Ingest failed:[/red] "
                f"{type(err).__name__ if err else 'Unknown'}: {err}\n\n"
                "Press [b]escape[/b] to go back."
            )
            self.query_one("#ingest-status", Static).update(label)

    def action_back(self) -> None:
        self.dismiss(None)

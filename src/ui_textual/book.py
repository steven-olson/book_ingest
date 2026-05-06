"""Book browser screen — a tree of containers on the left, the
selected container's content (children summary or page markdown) on
the right."""

from __future__ import annotations

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.screen import Screen
from textual.widgets import Footer, Header, Markdown, Tree
from textual.widgets.tree import TreeNode

from src.ingest.models import Book, Container


class BookScreen(Screen[None]):
    BINDINGS = [
        Binding("q", "back", "Back to list"),
        Binding("escape", "back", "Back to list"),
    ]

    def __init__(self, book: Book) -> None:
        super().__init__()
        self.book = book
        self.sub_title = (
            f"{book.title} — {book.page_count} pages, "
            f"{len(book.containers)} top-level containers"
        )

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with Horizontal(id="book-body"):
            yield Tree(self.book.title, id="container-tree")
            with VerticalScroll(id="content-scroll"):
                yield Markdown(_intro_markdown(self.book), id="content")
        yield Footer()

    def on_mount(self) -> None:
        tree: Tree[Container] = self.query_one("#container-tree", Tree)
        tree.show_root = True
        tree.root.expand()
        for container in self.book.containers:
            self._add_container(tree.root, container)
        tree.focus()

    def _add_container(
        self, parent: TreeNode[Container], container: Container
    ) -> None:
        is_leaf = not container.children
        node = parent.add(
            self._tree_label(container), data=container, allow_expand=not is_leaf
        )
        for child in container.children:
            self._add_container(node, child)

    @staticmethod
    def _tree_label(container: Container) -> str:
        pages = f"{container.start_page + 1}–{container.end_page + 1}"
        return f"{container.title}  [dim]({pages})[/dim]"

    @on(Tree.NodeHighlighted)
    def _on_node_highlighted(
        self, event: Tree.NodeHighlighted[Container]
    ) -> None:
        markdown = self.query_one("#content", Markdown)
        container = event.node.data
        if container is None:
            markdown.update(_intro_markdown(self.book))
            return
        markdown.update(_container_markdown(container))

    def action_back(self) -> None:
        self.dismiss()


def _intro_markdown(book: Book) -> str:
    return (
        f"# {book.title}\n\n"
        f"- **{book.page_count}** pages\n"
        f"- **{len(book.containers)}** top-level containers\n\n"
        "Use the tree on the left to navigate. Press **q** or **escape** "
        "to return to the PDF list."
    )


def _container_markdown(container: Container) -> str:
    page_range = f"pages {container.start_page + 1}–{container.end_page + 1}"
    if container.children:
        lines = [
            f"# {container.title}",
            "",
            f"_{page_range}_ — {len(container.children)} children",
            "",
        ]
        for child in container.children:
            kind = "container" if child.children else "leaf"
            child_pages = (
                f"{child.start_page + 1}–{child.end_page + 1}"
            )
            lines.append(
                f"- **{child.title}** — pages {child_pages} _({kind})_"
            )
        return "\n".join(lines)

    lines = [
        f"# {container.title}",
        "",
        f"_{page_range}_  ·  {len(container.paragraphs)} paragraphs",
        "",
    ]
    for p in container.paragraphs:
        if p.start_page == p.end_page:
            page_label = f"p. {p.start_page + 1}"
        else:
            page_label = f"pp. {p.start_page + 1}–{p.end_page + 1}"
        lines.append("")
        lines.append(f"**[{page_label}]** {p.text}")
    return "\n".join(lines)

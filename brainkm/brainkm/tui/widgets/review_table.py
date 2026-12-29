"""Review queue DataTable widget."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.widgets import DataTable, Static


class ReviewTable(Static):
    """DataTable showing pending review items with approve/reject actions.

    Empty state uses a muted non-selectable Static so the DataTable cursor
    highlight does not paint a full-width purple bar over the placeholder.
    """

    def __init__(
        self,
        *,
        id: str | None = None,
        classes: str | None = None,
    ) -> None:
        super().__init__(id=id, classes=classes or "")
        self._items: list[dict] = []

    def compose(self) -> ComposeResult:
        yield Static(
            "No pending review items.",
            id="review-empty",
            classes="review-empty",
        )
        table = DataTable(id="review-data-table", cursor_type="row", classes="hidden")
        table.add_column("Title")
        yield table

    @property
    def table(self) -> DataTable:
        return self.query_one("#review-data-table", DataTable)

    def set_items(self, items: list[dict]) -> None:
        """Populate the table with review items.

        Each item should have keys: node_id, subtype, confidence, title.
        """
        if items == self._items:
            return
        selected = self.get_selected_node_id()
        self._items = items
        table = self.table
        table.clear()
        empty = self.query_one("#review-empty", Static)
        if not items:
            self.set_empty()
            return
        empty.display = False
        table.remove_class("hidden")
        table.display = True
        selected_row = 0
        for row, item in enumerate(items):
            node_id = item["node_id"]
            table.add_row(self._truncate(item["title"], 40), key=node_id)
            if node_id == selected:
                selected_row = row
        table.move_cursor(row=selected_row, scroll=table.has_focus)

    def set_empty(self, message: str = "No pending review items.") -> None:
        """Show a muted empty state (no selectable DataTable cursor)."""
        table = self.table
        table.clear()
        table.add_class("hidden")
        table.display = False
        self._items = []
        empty = self.query_one("#review-empty", Static)
        empty.update(message)
        empty.display = True

    def _truncate(self, text: str, max_len: int) -> str:
        if len(text) <= max_len:
            return text
        return text[: max_len - 1] + "…"

    def get_selected_node_id(self) -> str | None:
        """Return the node_id of the currently selected row."""
        item = self.get_selected_item()
        if item is None:
            return None
        return item.get("node_id")

    def get_selected_item(self) -> dict | None:
        """Return the selected pending item dict, or None."""
        table = self.table
        if not self._items:
            return None
        if table.cursor_row is not None and table.cursor_row < len(self._items):
            return self._items[table.cursor_row]
        return None

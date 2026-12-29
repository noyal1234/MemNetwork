"""Confirmation dialog for discarding settings or archiving a review item."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from brainkm.tui.theme import bracket_label, escape_markup


class ConfirmDiscardModal(ModalScreen[bool]):
    """Show an optional scrollable record above the action consequences.

    Returns ``True`` if the user confirms, ``False`` for Cancel.
    Styles live in ``styles/app.tcss`` (``ConfirmDiscardModal`` rules) so
    custom design tokens resolve correctly.
    """

    BINDINGS = [
        ("escape", "cancel", "Cancel"),
    ]

    def __init__(
        self,
        *,
        title: str = "Unsaved changes",
        body: str = "You have unsaved config edits. Discard them and leave?",
        confirm_label: str = "Discard",
        impact: str = "",
    ) -> None:
        super().__init__()
        self.set_class(bool(impact), "with-impact")
        self._impact = impact
        self._title = title
        self._body = body
        self._confirm_label = confirm_label

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-discard-box"):
            yield Static(
                escape_markup(self._title),
                classes="modal-title",
            )
            if self._impact:
                with VerticalScroll(id="confirmation-record"):
                    yield Static(self._body, markup=False, classes="modal-body")
                yield Static(self._impact, markup=False, id="confirmation-impact")
            else:
                yield Static(self._body, markup=False, classes="modal-body")
            with Horizontal(classes="modal-buttons"):
                yield Button("Cancel" if self._impact else bracket_label("Cancel"), id="btn-cancel")
                yield Button(
                    self._confirm_label if self._impact else bracket_label(self._confirm_label),
                    id="btn-discard-confirm",
                    classes="-error",
                )

    def action_cancel(self) -> None:
        self.dismiss(False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-discard-confirm":
            self.dismiss(True)
        else:
            self.dismiss(False)

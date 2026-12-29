"""Search for TUI destinations and CLI commands discovered from Typer."""

from __future__ import annotations

from functools import partial
from typing import Any

from rich.markup import escape
from textual.app import ComposeResult
from textual.command import DiscoveryHit, Hit, Hits, Provider
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static

# Maps a CLI command's full name (e.g. "graph sync") to the TUI screen that
# lets the user run the equivalent action, so palette hits can jump straight
# there instead of merely describing the command.
_COMMAND_TO_SCREEN: dict[str, str] = {
    "configure": "dashboard",
    "graph sync": "actions",
    "graph status": "actions",
    "graph import": "actions",
    "graph extract": "actions",
    "bench run": "actions",
    "review list": "dashboard",
    "review approve": "dashboard",
    "review reject": "dashboard",
    "ollama doctor": "actions",
    "ollama apply": "actions",
    "groq doctor": "actions",
    "export": "actions",
    "repair": "actions",
    "viz": "actions",
    "install": "wizard",
    "uninstall": "actions",
}

_NAV_COMMANDS: tuple[tuple[str, str, str], ...] = (
    ("dashboard", "Go to Dashboard", "Brain status, Ollama/Groq/Graph health, review queue"),
    ("config", "Go to Config Editor", "Edit .brain/config.json via validated forms"),
    (
        "actions",
        "Go to Actions",
        "Run graph sync, viz, bench suites, doctor checks, export, repair",
    ),
    ("wizard", "Go to Wizard", "Guided first-run setup"),
)


def enumerate_cli_commands() -> list[dict[str, str]]:
    """Walk the live Typer/Click app tree to discover every registered command.

    Uses duck-typing (`hasattr(cmd, "commands")`) rather than
    `isinstance(cmd, click.Group)` — Typer vendors its own Click fork
    (`typer._click.core.Command`), so `isinstance` checks against the
    top-level `click` package silently fail to recognize Typer sub-groups
    such as `graph`, `bench`, `review`, `ollama`, and `groq`.
    """
    import typer

    from brainkm.cli import app as typer_app

    root = typer.main.get_command(typer_app)

    def walk(group: Any, prefix: str = "") -> list[dict[str, str]]:
        found: list[dict[str, str]] = []
        for name, cmd in sorted(group.commands.items()):
            full = f"{prefix} {name}".strip()
            if hasattr(cmd, "commands"):
                found.extend(walk(cmd, full))
            else:
                help_text = (cmd.help or cmd.short_help or "").split("\n")[0]
                found.append({"name": full, "help": help_text})
        return found

    return walk(root)


class BrainkmCommandProvider(Provider):
    """Find navigation targets and CLI references."""

    async def startup(self) -> None:
        try:
            self._cli_commands = enumerate_cli_commands()
        except Exception:
            # Introspection is best-effort — navigation hits must still work
            # even if the CLI module fails to import for some reason.
            self._cli_commands = []

    async def search(self, query: str) -> Hits:
        matcher = self.matcher(query)

        for screen_name, title, help_text in _NAV_COMMANDS:
            score = matcher.match(f"{title} {help_text}")
            if score > 0:
                yield Hit(
                    score,
                    matcher.highlight(f"Navigate · {title}"),
                    partial(self.app.switch_screen, screen_name),
                    help=help_text,
                )

        for entry in self._cli_commands:
            label = f"brainkm {entry['name']}"
            score = matcher.match(f"{label} {entry['help']}")
            if score > 0:
                screen_name = _COMMAND_TO_SCREEN.get(entry["name"])
                command = (
                    partial(self.app.switch_screen, screen_name)
                    if screen_name
                    else partial(self._show_cli_reference, label, entry["help"])
                )
                kind = "Navigate" if screen_name else "CLI reference"
                yield Hit(
                    score,
                    matcher.highlight(f"{kind} · {label}"),
                    command,
                    help=(f"Open {screen_name.title()} • " if screen_name else "")
                    + escape(entry["help"] or "Run from a terminal."),
                )

    def _show_cli_reference(self, label: str, help_text: str) -> None:
        self.app.push_screen(
            ReferenceDialog("CLI REFERENCE", f"{label} --help\n\n{help_text}".rstrip())
        )

    async def discover(self) -> Hits:
        """Hits shown before the user types anything."""
        for screen_name, title, help_text in _NAV_COMMANDS:
            yield DiscoveryHit(
                f"Navigate · {title}",
                partial(self.app.switch_screen, screen_name),
                help=help_text,
            )


class ReferenceDialog(ModalScreen):
    """A scrollable reference with a close control outside the scroll area."""

    BINDINGS = [("escape", "dismiss", "Close")]

    def __init__(self, heading: str, body: str) -> None:
        super().__init__()
        self.heading = heading
        self.body = body

    def compose(self) -> ComposeResult:
        with Vertical(id="shortcut-guide"):
            yield Static(self.heading, id="reference-heading")
            with VerticalScroll(id="reference-content"):
                yield Static(self.body, markup=False)
            yield Button("Esc  Close", id="reference-close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss()

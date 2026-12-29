"""brainkm configure — root Textual application."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable
from pathlib import Path

from textual.app import App, SystemCommand
from textual.binding import Binding
from textual.command import CommandPalette
from textual.screen import Screen

from brainkm.logging_config import install_tui_logging, restore_stderr_logging, set_tui_log_sink
from brainkm.tui.screens.actions import ActionsScreen
from brainkm.tui.screens.config_editor import ConfigEditorScreen
from brainkm.tui.screens.dashboard import DashboardScreen
from brainkm.tui.screens.wizard import WizardScreen
from brainkm.tui.theme import theme_css_variables, use_ansi16_palette
from brainkm.tui.widgets.command_palette import BrainkmCommandProvider, ReferenceDialog
from brainkm.tui.widgets.confirm_modal import ConfirmDiscardModal

_CSS_PATH = Path(__file__).resolve().parent / "styles" / "app.tcss"


class BrainkmConfigureApp(App):
    """Full-screen TUI for configuring and operating the brainkm project brain.

    Screens:
        - dashboard: read-only status overview (Phase 1)
        - config: form-based config editing (Phase 2)
        - actions: service invocations with streamed output (Phase 3)
        - wizard: first-run guided setup (Phase 4)
    """

    TITLE = "BrainKm"
    CSS_PATH = _CSS_PATH if _CSS_PATH.is_file() else None

    BINDINGS = [
        Binding("q", "quit", "Quit", show=True),
        Binding("question_mark", "help", "Help", show=True),
        Binding("d", "switch_screen('dashboard')", "Dashboard", show=True),
        Binding("c", "switch_screen('config')", "Config", show=True),
        Binding("a", "switch_screen('actions')", "Actions", show=True),
        Binding("w", "switch_screen('wizard')", "Wizard", show=True),
        Binding("slash", "command_palette", "Search", show=True),
        Binding("ctrl+p", "command_palette", "Search", show=False),
    ]

    COMMANDS = App.COMMANDS | {BrainkmCommandProvider}

    SCREENS = {
        "dashboard": DashboardScreen,
        "config": ConfigEditorScreen,
        "actions": ActionsScreen,
        "wizard": WizardScreen,
    }

    def __init__(self, project_dir: Path | None = None) -> None:
        from brainkm.services.install import resolve_project_dir

        # Always absolute + expanduser so Config/Wizard .env writes and doctor
        # probes hit the intended project when launched with --project-dir.
        self._project_dir = resolve_project_dir(project_dir)
        # Bind screen factories to project_dir as an *instance* attribute
        # before calling super().__init__() — App.__init__() copies
        # self.SCREENS into its internal registry immediately, so setting
        # this after the super call would silently be ignored and every
        # screen would be built with project_dir=None (falling back to cwd).
        self.SCREENS = {
            "dashboard": lambda: DashboardScreen(project_dir=self._project_dir),
            "config": lambda: ConfigEditorScreen(project_dir=self._project_dir),
            "actions": lambda: ActionsScreen(project_dir=self._project_dir),
            "wizard": lambda: WizardScreen(project_dir=self._project_dir),
        }
        super().__init__(ansi_color=True if use_ansi16_palette() else None)

    def get_css_variables(self) -> dict[str, str]:
        return {**super().get_css_variables(), **theme_css_variables()}

    def on_mount(self) -> None:
        """Open the dashboard for initialized brains or the wizard for setup."""
        # Re-bind the sink now that the App instance exists. Console handlers
        # were already stripped in ``configure_cmd`` before App.run().
        install_tui_logging(sink=self._forward_service_log)

        from brainkm.db.paths import brain_db_path
        from brainkm.services.config_loader import config_path

        self.update_header_subtitle()

        if brain_db_path(self._project_dir).is_file() and config_path(self._project_dir).is_file():
            self.push_screen("dashboard")
        else:
            self.push_screen("wizard")

    def update_header_subtitle(self, health: str | None = None) -> None:
        """Set Header subtitle to project path (+ optional compact health glyph)."""
        project = self._project_dir or Path.cwd()
        name = project.name or str(project)
        base = name
        if health:
            self.sub_title = f"{base}  ·  {health}"
        else:
            self.sub_title = base

    def on_unmount(self) -> None:
        set_tui_log_sink(None)
        # cli.configure_cmd restores stderr in a finally block; keep this as a
        # safety net when the app is launched outside the CLI entrypoint.
        restore_stderr_logging()

    def _forward_service_log(self, message: str, levelno: int) -> None:
        """Route brainkm logger output into the Actions/Wizard RichLog if present."""
        # Logging handlers may fire from worker threads — hop onto the UI loop.
        try:
            if self._thread_id == threading.get_ident():
                self._write_service_log(message, levelno)
            else:
                self.call_from_thread(self._write_service_log, message, levelno)
        except Exception:
            # App not fully running yet (or already exiting).
            pass

    def _write_service_log(self, message: str, levelno: int) -> None:
        screen = self.screen
        log_panel = getattr(screen, "log_panel", None)
        if log_panel is None:
            return
        if levelno >= logging.ERROR:
            log_panel.log_error(message)
        elif levelno >= logging.WARNING:
            log_panel.log_warning(message)
        else:
            log_panel.log_plain(message)

    def action_command_palette(self) -> None:
        if self.use_command_palette and not self.screen.is_modal:
            self.push_screen(
                CommandPalette(
                    id="--command-palette",
                    placeholder="Search screens, actions and CLI commands…",
                )
            )

    def get_system_commands(self, screen: Screen) -> Iterable[SystemCommand]:
        for name, help_text, callback, discover in super().get_system_commands(screen):
            if name == "Quit":
                help_text = "Exit brainkm configure"
            yield SystemCommand(f"Action · {name}", help_text, callback, discover)
        yield SystemCommand("Action · Help", "Open shortcuts for this screen", self.action_help)
        if isinstance(screen, DashboardScreen):
            yield SystemCommand(
                "Action · Graph Status",
                "Refresh and show the graph status",
                screen.action_graph,
            )

    def action_help(self) -> None:
        screen = self.screen
        if screen.is_modal:
            return
        lines = []
        if isinstance(screen, DashboardScreen):
            lines = ["DASHBOARD", "R  Refresh status    G  Graph Status    I  Diagnostics"]
            if screen.check_action("home", ()):
                lines.append("Esc  Return to overview")
            if screen.check_action("review_detail", ()):
                lines.extend(
                    [
                        "↑ / ↓  Select a review row    Enter  Open details",
                        "Y  Approve    N  Archive with confirmation",
                    ]
                )
            if screen.check_action("undo_rejection", ()):
                lines.append("U  Undo the last archive")
        elif isinstance(screen, ConfigEditorScreen):
            lines = [
                "CONFIG",
                "F1 Capture   F2 Retrieval   F3 Integrations   F4 Advanced",
                "Ctrl+S  Save changes when Save is enabled",
                "Esc  Return to Dashboard",
            ]
        elif isinstance(screen, ActionsScreen):
            lines = [
                "ACTIONS",
                "F1 Inspection   F2 Maintenance   F3 Benchmarks   F4 Removal",
                "↑ / ↓  Select a command    Enter  Run the focused command",
                "L  Switch between output and commands",
                "Esc  Return to Dashboard",
            ]
        elif isinstance(screen, WizardScreen):
            lines = [
                "SETUP WIZARD",
                "Tab  Move through the current stage",
                "Enter  Activate the focused button",
                "Esc  Close the log or return to Dashboard",
            ]
        lines.extend(
            [
                "",
                "NAVIGATION",
                "D Dashboard    C Config    A Actions    W Wizard",
                "/ or Ctrl+P  Search     ?  Help     Q  Quit",
                "Tab / Shift+Tab  Move focus",
                "",
                "SEARCH",
                "↑ / ↓  Select a result    Enter  Open or run it",
                "Navigate opens a screen. Action runs a TUI command.",
                "CLI reference opens terminal command help.",
                "Esc  Close Search",
            ]
        )
        self.push_screen(ReferenceDialog("KEYBOARD SHORTCUTS", "\n".join(lines).lstrip()))

    def switch_screen(self, screen_name: str) -> None:
        """Switch to a named screen, guarding unsaved Config edits."""
        if screen_name == "dashboard" and isinstance(self.screen, DashboardScreen):
            self.screen.action_home()
            return
        if screen_name == "config" and isinstance(self.screen, ConfigEditorScreen):
            return
        self._leave_config(lambda: self._do_switch_screen(screen_name))

    def action_quit(self) -> None:
        self._leave_config(self.exit)

    def _leave_config(self, proceed: Callable[[], None]) -> None:
        current = self.screen
        if isinstance(current, ConfigEditorScreen):
            if current.is_saving or current.is_reloading:
                self.notify("Wait for the current settings operation to finish.")
                return
            if current.is_dirty:

                def after(discard: bool | None) -> None:
                    if discard:
                        current.discard(proceed)

                self.push_screen(ConfirmDiscardModal(), after)
                return
        proceed()

    def _do_switch_screen(self, screen_name: str) -> None:
        try:
            self.pop_screen()
        except Exception:
            pass
        self.push_screen(screen_name)
        if screen_name == "dashboard":
            dashboard = self.get_screen("dashboard")
            if isinstance(dashboard, DashboardScreen) and dashboard.is_mounted:
                dashboard.action_home()
                dashboard.action_refresh()

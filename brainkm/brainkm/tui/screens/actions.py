"""Actions screen — service invocations with streaming RichLog output."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Static
from textual.worker import Worker, WorkerState

from brainkm.tui.theme import escape_markup
from brainkm.tui.widgets.rich_log_panel import RichLogPanel

GROUPS = {
    "Inspection": "graph-status",
    "Maintenance": "graph-sync",
    "Benchmarks": "bench-token",
    "Removal": "uninstall",
}


class ActionsScreen(Screen):
    """Phase 3 — run service operations with live streamed output."""

    BINDINGS = [
        *[
            Binding(f"f{i}", f"jump('{target}')", name, show=False)
            for i, (name, target) in enumerate(GROUPS.items(), 1)
        ],
        ("l", "log", "Output"),
        ("d", "switch_dashboard", "Dashboard"),
        ("c", "switch_config", "Config"),
        ("w", "switch_wizard", "Wizard"),
        ("escape", "switch_dashboard", "Back"),
    ]

    def __init__(self, project_dir: Path | None = None) -> None:
        super().__init__()
        self._project_dir = project_dir
        self._viz_handle: Any = None
        self._active_commands: dict[Worker, str] = {}
        self._last_command = "graph-status"

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical(id="actions-container"):
            with Horizontal(id="action-groups"):
                for number, (name, target) in enumerate(GROUPS.items(), 1):
                    yield Button(f"F{number} {name}", id=f"jump-{target}")
            with Horizontal(id="action-workspace"):
                with VerticalScroll(id="action-picker"):
                    with Vertical(id="action-buttons"):
                        yield Static("INSPECTION", classes="action-heading")
                        yield Button("Graph Status", id="btn-graph-status")
                        yield Button("Ollama Doctor", id="btn-ollama-doctor")
                        yield Button("Groq Doctor", id="btn-groq-doctor")
                        yield Button("Cursor Doctor", id="btn-cursor-doctor")
                        yield Button("Open Viz", id="btn-viz-open")
                        yield Button("Viz Demo", id="btn-viz-demo")
                        yield Static("MAINTENANCE", classes="action-heading")
                        yield Button("Graph Sync", id="btn-graph-sync")
                        yield Button("Export", id="btn-export")
                        yield Button("Repair", id="btn-repair")
                        yield Static("BENCHMARKS", classes="action-heading")
                        for suite in (
                            "token",
                            "abstention",
                            "dmr",
                            "longmem",
                            "budget",
                            "compaction",
                        ):
                            yield Button(f"Bench: {suite}", id=f"btn-bench-{suite}")
                        yield Static("REMOVAL", classes="action-heading")
                        yield Button("Uninstall", id="btn-uninstall", classes="-error")
                yield RichLogPanel(title="OUTPUT  /  Ready", id="action-log")
        yield Footer()

    def on_resize(self, event: events.Resize) -> None:
        self.set_class(event.size.width < 70, "narrow-toolbar")
        self.set_class(event.size.width < 100 or event.size.height < 32, "compact-actions")
        if self.focused:
            self.call_after_refresh(self.focused.scroll_visible, animate=False)

    def on_mount(self) -> None:
        self.log_panel.rich_log.min_width = 1
        self.log_panel.log_info("Choose a command and press Enter to run it.")
        self.action_jump("graph-status")

    def action_jump(self, target: str) -> None:
        button = self.query_one(f"#btn-{target}", Button)
        button.focus(scroll_visible=False)
        self.query_one("#action-picker", VerticalScroll).scroll_to_widget(
            button, center=True, animate=False
        )

    def action_log(self) -> None:
        if self.log_panel.rich_log.has_focus:
            self.action_jump(self._last_command)
        else:
            if isinstance(self.focused, Button) and (self.focused.id or "").startswith("btn-"):
                self._last_command = self.focused.id.removeprefix("btn-")
            self.log_panel.rich_log.focus()

    def on_key(self, event: events.Key) -> None:
        if event.key not in ("up", "down") or not isinstance(self.focused, Button):
            return
        buttons = list(self.query("#action-buttons Button"))
        if self.focused in buttons:
            event.stop()
            index = buttons.index(self.focused) + (1 if event.key == "down" else -1)
            buttons[index % len(buttons)].focus()

    @property
    def log_panel(self) -> RichLogPanel:
        return self.query_one("#action-log", RichLogPanel)

    # ------------------------------------------------------------------
    # Button handlers
    # ------------------------------------------------------------------

    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id or ""
        if btn_id.startswith("jump-"):
            self.action_jump(btn_id.removeprefix("jump-"))
            return
        self._last_command = btn_id.removeprefix("btn-")
        handlers = {
            "btn-graph-sync": self._run_graph_sync,
            "btn-graph-status": self._run_graph_status,
            "btn-ollama-doctor": self._run_ollama_doctor,
            "btn-groq-doctor": self._run_groq_doctor,
            "btn-cursor-doctor": self._run_cursor_doctor,
            "btn-export": self._run_export,
            "btn-repair": self._run_repair,
            "btn-viz-open": self._run_viz_open,
            "btn-viz-demo": self._run_viz_demo,
            "btn-uninstall": self._prompt_uninstall,
        }
        if btn_id.startswith("btn-bench-"):
            suite = btn_id.replace("btn-bench-", "")
            self._run_bench(suite)
            return

        handler = handlers.get(btn_id)
        if handler:
            handler()
        else:
            self.log_panel.log_warning(f"No handler for button: {btn_id}")

    def _begin_action(self, message: str) -> None:
        """Clear prior output and write a fresh start line."""
        self.log_panel.clear()
        self.log_panel.log_info(message)
        self.log_panel.rich_log.focus()

    def _track(self, worker: Worker, title: str) -> None:
        self._active_commands[worker] = title
        self._update_status()

    def _update_status(self, outcome: str = "Ready") -> None:
        if self._active_commands:
            count = len(self._active_commands)
            extra = f" (+{count - 1})" if count > 1 else ""
            outcome = f"Running  ·  {next(reversed(self._active_commands.values()))}{extra}"
        title = self.log_panel.query_one(".log-title", Static)
        title.update(f"OUTPUT  /  {outcome}")

    # ------------------------------------------------------------------
    # Service workers
    # ------------------------------------------------------------------

    def _run_graph_sync(self) -> None:
        self._begin_action("Starting graph sync…")
        self._track(self._do_graph_sync(), "Graph Sync")

    @work(thread=True, group="action", exit_on_error=False)
    def _do_graph_sync(self) -> dict[str, Any]:
        from brainkm.services.config_loader import load_brain_config
        from brainkm.services.graphify_sync import sync_graph

        try:
            cfg = load_brain_config(self._project_dir)
            result = sync_graph(
                project_dir=self._project_dir,
                config=cfg,
                extract=True,
            )
            return {
                "action": "graph_sync",
                "status": result.status,
                "message": result.message,
                "node_count": result.import_result.node_count if result.import_result else 0,
                "edge_count": result.import_result.edge_count if result.import_result else 0,
            }
        except Exception as exc:
            return {"action": "graph_sync", "status": "error", "message": str(exc)}

    def _run_graph_status(self) -> None:
        self._begin_action("Fetching graph status…")
        self._track(self._do_graph_status(), "Graph Status")

    @work(thread=True, group="action", exit_on_error=False)
    def _do_graph_status(self) -> dict[str, Any]:
        from brainkm.services.config_loader import load_brain_config
        from brainkm.services.graphify_sync import build_graph_status

        try:
            cfg = load_brain_config(self._project_dir)
            status = build_graph_status(self._project_dir, cfg)
            return {"action": "graph_status", **status}
        except Exception as exc:
            return {"action": "graph_status", "error": str(exc)}

    def _run_ollama_doctor(self) -> None:
        self._begin_action("Running Ollama doctor…")
        self._track(self._do_ollama_doctor(), "Ollama Doctor")

    @work(thread=True, group="action", exit_on_error=False)
    def _do_ollama_doctor(self) -> dict[str, Any]:
        from brainkm.services.ollama_advisor import build_doctor_report, format_doctor_report

        try:
            report = build_doctor_report(project_dir=self._project_dir)
            return {
                "action": "ollama_doctor",
                "formatted": format_doctor_report(report),
            }
        except Exception as exc:
            return {"action": "ollama_doctor", "error": str(exc)}

    def _run_groq_doctor(self) -> None:
        self._begin_action("Running Groq doctor…")
        self._track(self._do_groq_doctor(), "Groq Doctor")

    @work(thread=True, group="action", exit_on_error=False)
    def _do_groq_doctor(self) -> dict[str, Any]:
        from brainkm.services.groq_advisor import build_groq_report, format_groq_report

        try:
            report = build_groq_report(project_dir=self._project_dir)
            return {
                "action": "groq_doctor",
                "formatted": format_groq_report(report),
            }
        except Exception as exc:
            return {"action": "groq_doctor", "error": str(exc)}

    def _run_cursor_doctor(self) -> None:
        self._begin_action("Running Cursor doctor…")
        self._track(self._do_cursor_doctor(), "Cursor Doctor")

    @work(thread=True, group="action", exit_on_error=False)
    def _do_cursor_doctor(self) -> dict[str, Any]:
        from brainkm.services.cursor_advisor import (
            build_cursor_doctor_report,
            format_cursor_report,
        )

        try:
            report = build_cursor_doctor_report(project_dir=self._project_dir)
            return {
                "action": "cursor_doctor",
                "formatted": format_cursor_report(report),
            }
        except Exception as exc:
            return {"action": "cursor_doctor", "error": str(exc)}

    def _run_export(self) -> None:
        self._begin_action("Exporting neurons…")
        self._track(self._do_export(), "Export")

    @work(thread=True, group="action", exit_on_error=False)
    def _do_export(self) -> dict[str, Any]:
        from brainkm.services.export import export_markdown

        try:
            result = export_markdown(project_dir=self._project_dir)
            return {
                "action": "export",
                "neuron_count": result.neuron_count,
                "path": str(result.path),
            }
        except Exception as exc:
            return {"action": "export", "error": str(exc)}

    def _run_repair(self) -> None:
        self._begin_action("Running brain repair…")
        self._track(self._do_repair(), "Repair")

    @work(thread=True, group="action", exit_on_error=False)
    def _do_repair(self) -> dict[str, Any]:
        from brainkm.services.repair import repair_brain

        try:
            result = repair_brain(project_dir=self._project_dir)
            return {
                "action": "repair",
                "fts_rows": result.fts_rows_rebuilt,
                "integrity_ok": result.integrity_ok,
            }
        except Exception as exc:
            return {"action": "repair", "error": str(exc)}

    def _run_bench(self, suite: str) -> None:
        self._begin_action(f"Running bench suite: {suite}…")
        self._track(self._do_bench(suite), f"Bench: {suite}")

    @work(thread=True, group="action", exit_on_error=False)
    def _do_bench(self, suite: str) -> dict[str, Any]:
        from brainkm.bench.bench_runner import format_suite_result, run_bench_suite
        from brainkm.db.paths import brain_db_path

        db_path = brain_db_path(self._project_dir)
        try:
            result = run_bench_suite(suite, db_path)
        except Exception as exc:
            return {"action": "bench", "suite": suite, "error": str(exc)}
        return {
            "action": "bench",
            "suite": suite,
            "formatted": format_suite_result(result),
            "passed": result.passed,
            "total": result.total,
        }

    def _run_viz_open(self) -> None:
        self._begin_action("Opening 3D neuron graph visualization…")
        self._track(self._do_viz(demo=False), "Open Viz")

    def _run_viz_demo(self) -> None:
        self._begin_action("Opening viz demo (synthetic neurons)…")
        self._track(self._do_viz(demo=True), "Viz Demo")

    @work(thread=True, group="action", exit_on_error=False)
    def _do_viz(self, demo: bool = False) -> dict[str, Any]:
        import webbrowser

        from brainkm.services.viz import VizServerHandle, start_viz_server

        # Reuse a live server: refresh browser only.
        existing: VizServerHandle | None = self._viz_handle
        if existing is not None and existing.thread.is_alive() and existing.demo == demo:
            webbrowser.open(existing.url)
            return {
                "action": "viz",
                "url": existing.url,
                "node_count": existing.node_count,
                "edge_count": existing.edge_count,
                "demo": demo,
                "reused": True,
            }

        if existing is not None:
            try:
                existing.stop()
            except Exception:
                pass

        try:
            handle = start_viz_server(
                project_dir=self._project_dir,
                port=5757,
                open_browser=True,
                demo=demo,
            )
        except FileNotFoundError as exc:
            return {"action": "viz", "error": str(exc), "demo": demo, "handle": None}
        except OSError as exc:
            return {
                "action": "viz",
                "error": f"Could not bind viz port: {exc}",
                "demo": demo,
                "handle": None,
            }

        return {
            "action": "viz",
            "url": handle.url,
            "node_count": handle.node_count,
            "edge_count": handle.edge_count,
            "demo": demo,
            "reused": False,
            "handle": handle,
        }

    # ------------------------------------------------------------------
    # Uninstall (modal-confirmed — removes wiring, keeps .brain/ unless purge)
    # ------------------------------------------------------------------

    def _prompt_uninstall(self) -> None:
        from brainkm.services.connect import detect_wired_clients
        from brainkm.tui.widgets.uninstall_modal import UninstallChoice, UninstallModal

        try:
            wired = detect_wired_clients(self._project_dir)
        except Exception:
            wired = []

        def _after(choice: UninstallChoice | None) -> None:
            if choice is None:
                return
            self._begin_action(
                f"Uninstalling brainkm for {', '.join(choice.clients)}"
                f"{' + purging .brain/' if choice.purge else ''}…"
            )
            self._track(self._do_uninstall(choice.clients, choice.purge), "Uninstall")

        self.app.push_screen(
            UninstallModal(project_dir=self._project_dir, wired=wired),
            _after,
        )

    @work(thread=True, group="action", exit_on_error=False)
    def _do_uninstall(self, clients: list[str], purge: bool) -> dict[str, Any]:
        from brainkm.services.uninstall import run_uninstall

        try:
            result = run_uninstall(
                project_dir=self._project_dir,
                clients=clients,
                purge=purge,
            )
        except Exception as exc:
            return {"action": "uninstall", "error": str(exc)}
        root = result.project_dir

        def _rel(path: Path) -> str:
            try:
                return str(path.relative_to(root))
            except ValueError:
                return str(path)

        return {
            "action": "uninstall",
            "clients": result.clients,
            "purged": result.purged,
            "removed": [_rel(p) for p in result.files_removed],
            "cleaned": [_rel(p) for p in result.files_rewritten],
            "warnings": list(result.warnings),
            "changed": result.changed,
        }

    def on_unmount(self) -> None:
        handle = self._viz_handle
        if handle is not None:
            try:
                handle.stop()
            except Exception:
                pass
            self._viz_handle = None

    # ------------------------------------------------------------------
    # Worker result handler
    # ------------------------------------------------------------------

    def _on_worker_state_changed(self, event: Worker.StateChanged) -> None:
        if event.worker.group != "action":
            return

        if event.state not in (WorkerState.SUCCESS, WorkerState.ERROR, WorkerState.CANCELLED):
            return
        name = self._active_commands.pop(event.worker, "Action")
        outcome = "Cancelled" if event.state == WorkerState.CANCELLED else "Failed"
        if event.state == WorkerState.SUCCESS:
            result = event.worker.result
            self._handle_action_result(result)
            if isinstance(result, dict):
                outcome = self._outcome(result)
        elif event.state == WorkerState.ERROR:
            err = event.worker.error
            self.log_panel.log_error(f"Action failed: {err}")
            self.notify(escape_markup(str(err)), severity="error", timeout=8)

        self._update_status(f"{outcome}  ·  {name}")

    @staticmethod
    def _outcome(result: dict[str, Any]) -> str:
        if result.get("error") or result.get("integrity_ok") is False:
            return "Failed"
        if result.get("action") == "graph_sync":
            status = result.get("status")
            if status in ("skipped", "skipped_locked", "skipped_empty"):
                return "Skipped"
            if status in ("extract_failed", "missing_graph", "error"):
                return "Failed"
        if result.get("action") == "bench" and result.get("passed") != result.get("total"):
            return "Failed"
        if result.get("action") == "uninstall" and not result.get("changed"):
            return "No changes"
        return "Complete"

    def _handle_action_result(self, result: dict[str, Any]) -> None:
        if not isinstance(result, dict):
            self.log_panel.log_error(f"Unexpected result: {result!r}")
            return

        action = result.get("action", "")
        if result.get("error") and action not in {"bench", "viz"}:
            self.log_panel.log_error(str(result["error"]))
            self.notify(escape_markup(str(result["error"])), severity="error", timeout=8)
            return

        if action == "graph_sync":
            status = result.get("status", "?")
            if status in ("skipped", "skipped_locked", "skipped_empty"):
                self.log_panel.log_warning(f"Graph sync skipped: {result.get('message', status)}")
            elif status in ("extract_failed", "missing_graph", "error"):
                self.log_panel.log_error(result.get("message", status))
            else:
                self.log_panel.log_success(
                    f"Synced: {result.get('node_count', 0)} code nodes, "
                    f"{result.get('edge_count', 0)} edges (status={status})"
                )

        elif action == "graph_status":
            for key in (
                "graphify_found",
                "graph_json_exists",
                "graph_stale",
                "graph_available",
                "code_node_count",
                "auto_sync_enabled",
                "watch_filesystem_enabled",
            ):
                if key in result:
                    self.log_panel.log_plain(f"{key}: {result[key]}")

        elif action in ("ollama_doctor", "groq_doctor", "cursor_doctor"):
            formatted = result.get("formatted", "")
            for line in formatted.strip().splitlines():
                self.log_panel.log_plain(line)

        elif action == "export":
            self.log_panel.log_success(
                f"Exported {result.get('neuron_count', 0)} neurons to {result.get('path', '?')}"
            )

        elif action == "repair":
            integrity = result.get("integrity_ok", False)
            fts = result.get("fts_rows", 0)
            if integrity:
                self.log_panel.log_success(f"Repair complete: {fts} FTS rows rebuilt, integrity OK")
            else:
                self.log_panel.log_error(f"Repair: {fts} FTS rows rebuilt, integrity FAILED")

        elif action == "bench":
            if result.get("error"):
                self.log_panel.log_error(f"Bench failed: {result['error']}")
                return
            passed = result.get("passed", 0)
            total = result.get("total", 0)
            suite = result.get("suite", "?")
            formatted = result.get("formatted", "")
            for line in formatted.strip().splitlines():
                self.log_panel.log_plain(line)
            if passed == total:
                self.log_panel.log_success(f"{suite}: {passed}/{total} passed")
            else:
                self.log_panel.log_error(f"{suite}: {passed}/{total} passed")

        elif action == "uninstall":
            for rel in result.get("removed", []):
                self.log_panel.log_plain(f"removed {rel}")
            for rel in result.get("cleaned", []):
                self.log_panel.log_plain(f"cleaned {rel}")
            for warning in result.get("warnings", []):
                self.log_panel.log_warning(warning)
            clients = ", ".join(result.get("clients", [])) or "?"
            if not result.get("changed"):
                self.log_panel.log_warning(f"No brainkm wiring found for {clients}.")
                return
            suffix = " and deleted .brain/" if result.get("purged") else " (.brain/ kept)"
            self.log_panel.log_success(f"Uninstalled brainkm for {clients}{suffix}")
            self.notify(
                f"brainkm uninstalled for {clients}{suffix}",
                severity="warning",
                timeout=8,
            )

        elif action == "viz":
            if "handle" in result:
                self._viz_handle = result.get("handle")
            if result.get("error"):
                self.log_panel.log_error(result["error"])
                self.notify(escape_markup(result["error"]), severity="error", timeout=8)
                return
            mode = "demo" if result.get("demo") else "live"
            reused = " (already running)" if result.get("reused") else ""
            self.log_panel.log_success(
                f"Viz {mode}{reused}: {result.get('node_count', 0)} neurons, "
                f"{result.get('edge_count', 0)} edges → {result.get('url', '?')}"
            )
            self.notify(
                f"Opened {result.get('url', 'viz')} in browser",
                severity="information",
                timeout=5,
            )

    # ------------------------------------------------------------------
    # Screen switching
    # ------------------------------------------------------------------

    def action_switch_dashboard(self) -> None:
        self.app.switch_screen("dashboard")

    def action_switch_config(self) -> None:
        self.app.switch_screen("config")

    def action_switch_wizard(self) -> None:
        self.app.switch_screen("wizard")

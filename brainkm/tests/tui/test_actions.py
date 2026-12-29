"""Tests for the Actions screen — service invocations + log output."""

from __future__ import annotations

from pathlib import Path

import pytest

from brainkm.tui.app import BrainkmConfigureApp
from brainkm.tui.widgets.rich_log_panel import RichLogPanel


@pytest.mark.parametrize(
    "button_id",
    [
        "btn-graph-sync",
        "btn-graph-status",
        "btn-ollama-doctor",
        "btn-groq-doctor",
        "btn-cursor-doctor",
        "btn-export",
        "btn-repair",
        "btn-bench-token",
        "btn-viz-demo",
    ],
)
async def test_action_button_does_not_crash(
    tui_project: Path, button_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("webbrowser.open", lambda *_a, **_k: True)
    monkeypatch.setattr(
        "brainkm.services.graphify_sync.sync_graph",
        lambda **_kwargs: type(
            "R",
            (),
            {
                "status": "skipped",
                "message": "mocked",
                "import_result": None,
            },
        )(),
    )
    monkeypatch.setattr(
        "brainkm.services.bench_runner.run_bench_suite",
        lambda suite, db_path: type(
            "B",
            (),
            {"suite": suite, "passed": 1, "total": 1, "cases": []},
        )(),
    )
    monkeypatch.setattr(
        "brainkm.services.repair.repair_brain",
        lambda **_kwargs: type(
            "Rep",
            (),
            {"fts_rows_rebuilt": 0, "integrity_ok": True, "secrets_archived": 0},
        )(),
    )
    monkeypatch.setattr(
        "brainkm.services.viz.start_viz_server",
        lambda **_kwargs: type(
            "H",
            (),
            {
                "url": "http://127.0.0.1:5757/",
                "port": 5757,
                "thread": type("T", (), {"is_alive": lambda self: True})(),
                "stop": lambda self: None,
            },
        )(),
    )

    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(140, 60)) as pilot:
        app.switch_screen("actions")
        await pilot.pause(0.3)
        await pilot.click(f"#{button_id}")
        await pilot.pause(0.5)
        assert app.screen is not None
        handle = getattr(app.screen, "_viz_handle", None)
        if handle is not None:
            handle.stop()
            app.screen._viz_handle = None


def test_actions_graph_sync_has_no_sticky_primary() -> None:
    """Purple fill is focus-only on Actions — permanent -primary looked like dual selection."""
    from brainkm.tui.screens import actions as actions_mod

    src = Path(actions_mod.__file__).read_text(encoding="utf-8")
    assert 'id="btn-graph-sync", classes="-primary"' not in src
    assert 'id="btn-graph-sync"' in src


async def test_viz_demo_writes_url_to_log(
    tui_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("webbrowser.open", lambda *_a, **_k: True)
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(140, 60)) as pilot:
        app.switch_screen("actions")
        await pilot.pause(0.3)
        await pilot.click("#btn-viz-demo")
        await pilot.pause(2.0)
        log = app.screen.query_one("#action-log", RichLogPanel)
        text = " ".join(str(line) for line in log.rich_log.lines)
        assert "http://127.0.0.1:" in text or "Viz" in text
        handle = app.screen._viz_handle
        if handle is not None:
            handle.stop()


async def test_action_button_writes_to_log(tui_project: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(140, 60)) as pilot:
        app.switch_screen("actions")
        await pilot.pause(0.3)
        await pilot.click("#btn-graph-status")
        await pilot.pause(2.0)
        log = app.screen.query_one("#action-log", RichLogPanel)
        assert len(log.rich_log.lines) >= 2


async def test_uninstall_button_opens_modal_and_cancel_keeps_wiring(tui_project: Path) -> None:
    """The destructive action is modal-gated — Cancel must leave the project wired."""
    from brainkm.services.install import run_install
    from brainkm.tui.widgets.uninstall_modal import UninstallModal

    run_install(project_dir=tui_project, dev=True, no_graph=True, client="cursor")

    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(140, 60)) as pilot:
        app.switch_screen("actions")
        await pilot.pause(0.3)
        await pilot.click("#btn-uninstall")
        await pilot.pause(0.3)
        assert isinstance(app.screen, UninstallModal)
        # Cursor is wired, so its checkbox is pre-selected.
        assert app.screen.selected_clients() == ["cursor"]
        await pilot.click("#btn-uninstall-cancel")
        await pilot.pause(0.3)
        assert (tui_project / ".cursor" / "mcp.json").is_file()


async def test_uninstall_modal_confirm_removes_wiring(tui_project: Path) -> None:
    from brainkm.services.install import run_install

    run_install(project_dir=tui_project, dev=True, no_graph=True, client="cursor")

    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(140, 60)) as pilot:
        app.switch_screen("actions")
        await pilot.pause(0.3)
        await pilot.click("#btn-uninstall")
        await pilot.pause(0.3)
        await pilot.click("#btn-uninstall-confirm")
        await pilot.pause(2.0)
        assert not (tui_project / ".cursor" / "mcp.json").exists()
        # .brain/ is user data — the purge box was left unchecked.
        assert (tui_project / ".brain").is_dir()
        log = app.screen.query_one("#action-log", RichLogPanel)
        text = " ".join(str(line) for line in log.rich_log.lines)
        assert "Uninstalled brainkm" in text


async def test_export_writes_to_this_projects_brain_dir(tui_project: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(140, 60)) as pilot:
        app.switch_screen("actions")
        await pilot.pause(0.3)
        await pilot.click("#btn-export")
        await pilot.pause(1.0)
        exports_dir = tui_project / ".brain" / "exports"
        assert exports_dir.is_dir()
        assert list(exports_dir.glob("*.md"))


async def test_compact_actions_show_full_labels_and_visible_graph_output(tui_project: Path) -> None:
    from textual.widgets import Button

    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("a")
        await pilot.pause()
        screen = app.screen
        for name in ("graph-sync", "graph-status", "bench-token", "bench-abstention"):
            button = screen.query_one(f"#btn-{name}", Button)
            assert button.content_size.width >= button.label.cell_length
        await pilot.click("#btn-graph-status")
        await pilot.pause(0.7)
        log = screen.query_one("#action-log-richlog")
        assert screen.can_view_partial(log)
        assert log.has_focus
        assert any("graph_available" in line.text for line in log.lines)


@pytest.mark.parametrize("size", [(80, 24), (120, 40)])
async def test_actions_navigation_output_and_safe_removal(tui_project: Path, size) -> None:
    from textual.widgets import Checkbox

    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=size) as pilot:
        await pilot.press("a")
        await pilot.pause()
        screen = app.screen
        picker = screen.query_one("#action-picker")
        log = screen.log_panel.rich_log
        if size[0] == 80:
            assert picker.region.bottom <= log.region.y
        else:
            assert picker.region.right <= log.region.x
        commands = list(screen.query("#action-buttons Button"))
        assert len(commands) == 16
        for button in commands:
            assert button.has_focus
            assert button.content_size.width >= button.label.cell_length
            assert picker.scrollable_content_region.contains_region(button.region)
            await pilot.press("down")
            await pilot.pause(0.2)
        for number, target in [(2, "graph-sync"), (3, "bench-token"), (4, "uninstall")]:
            await pilot.press(f"f{number}")
            await pilot.pause()
            assert screen.query_one(f"#btn-{target}").has_focus
        await pilot.press("enter")
        await pilot.pause()
        assert not app.screen.query_one("#uninstall-purge", Checkbox).value
        for name in ("cancel", "confirm"):
            button = app.screen.query_one(f"#btn-uninstall-{name}")
            assert app.screen.region.contains_region(button.region)
        await pilot.press("escape", "f1", "enter")
        await pilot.pause(0.6)
        assert log.has_focus
        assert "Complete  ·  Graph Status" in str(screen.query_one(".log-title").render())
        assert any("graph_available" in line.text for line in log.lines)
        await pilot.press("l")
        assert commands[0].has_focus
        await pilot.press("l")
        assert log.has_focus


async def test_running_command_survives_resize_and_reports_failure(
    tui_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from threading import Event

    finish = Event()

    def check_graph(*args, **kwargs):
        finish.wait(timeout=8)
        raise ValueError("Graph unavailable")

    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("a")
        monkeypatch.setattr("brainkm.services.graphify_sync.build_graph_status", check_graph)
        screen = app.screen
        await pilot.press("f3", "l", "l")
        assert screen.query_one("#btn-bench-token").has_focus
        await pilot.press("f1", "enter")
        title = screen.query_one(".log-title")
        try:
            await pilot.resize_terminal(80, 24)
            await pilot.pause()
            assert "Running  ·  Graph Status" in str(title.render())
            assert screen.can_view_partial(screen.log_panel.rich_log)
        finally:
            finish.set()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert "Failed  ·  Graph Status" in str(title.render())
        assert any("Graph unavailable" in line.text for line in screen.log_panel.rich_log.lines)

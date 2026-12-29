"""SVG snapshot regression tests for the configure TUI (dark theme)."""

from __future__ import annotations

from pathlib import Path

import pytest

from brainkm.tui.app import BrainkmConfigureApp
from brainkm.tui.screens.config_editor import ConfigEditorScreen
from brainkm.tui.screens.dashboard import DashboardScreen


@pytest.fixture(autouse=True)
def _stable_tui_log_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BRAINKM_TUI_FIXED_TIME", "12:00:00")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("COLORTERM", "truecolor")
    monkeypatch.setenv("TERM", "xterm-256color")

    # Snapshot the same local machine on every runner, independent of installed CLIs,
    # hardware, network services and the order in which worker threads finish.
    def refresh(screen: DashboardScreen) -> None:
        screen._render_brain_status(
            {
                "distill_display": "rules (pattern-match offline)",
                "distill_color": "ok",
                "db_size": "256 KB",
                "commit_trace_label": "off",
            }
        )
        screen._render_serve_status({"transport": "stdio", "running": False})
        screen._render_ollama_status(
            {
                "reachable": False,
                "ram": "16 GB",
                "gpu": "cpu-only",
                "tier": "small",
                "recommended": "qwen2.5:3b",
                "config_model": "qwen2.5:3b",
                "match": True,
            }
        )
        screen._render_groq_status({"api_key_present": False, "error": "No API key"})
        screen._render_graph_status({"graphify_found": True, "graph_stale": False})
        screen._render_mcp_doctor({"items": [("Transport", "stdio", "ok")]})
        screen._render_review_status([])

    monkeypatch.setattr(DashboardScreen, "action_refresh", refresh)
    monkeypatch.setattr(
        ConfigEditorScreen,
        "_load_distill_status",
        lambda screen: screen._apply_distill_status({"line": "Distill readiness: rules OK"}),
    )


async def _pause(pilot) -> None:
    await pilot.pause()


def test_snapshot_dashboard(snap_compare, tui_project: Path) -> None:
    async def go(pilot) -> None:
        await pilot.pause()
        pilot.app.sub_title = "/tmp/brainkm-tui-snapshot"
        await pilot.pause()

    assert snap_compare(
        BrainkmConfigureApp(project_dir=tui_project),
        terminal_size=(100, 36),
        run_before=go,
    )


def test_snapshot_config(snap_compare, tui_project: Path) -> None:
    async def go(pilot) -> None:
        await pilot.pause()
        pilot.app.sub_title = "/tmp/brainkm-tui-snapshot"
        await pilot.press("c")
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()

    assert snap_compare(
        BrainkmConfigureApp(project_dir=tui_project),
        terminal_size=(100, 36),
        run_before=go,
    )


def test_snapshot_actions(snap_compare, tui_project: Path) -> None:
    async def go(pilot) -> None:
        await pilot.pause()
        pilot.app.sub_title = "/tmp/brainkm-tui-snapshot"
        await pilot.press("a")
        await pilot.pause()

    assert snap_compare(
        BrainkmConfigureApp(project_dir=tui_project),
        terminal_size=(100, 36),
        run_before=go,
    )


def test_snapshot_wizard(snap_compare, tmp_path: Path) -> None:
    async def go(pilot) -> None:
        await pilot.pause()
        pilot.app.sub_title = "/tmp/brainkm-wizard-snapshot"
        pilot.app.screen.query_one("#wizard-project-path").update(
            "Project: /tmp/brainkm-wizard-snapshot"
        )
        await pilot.pause()

    assert snap_compare(
        BrainkmConfigureApp(project_dir=tmp_path),
        terminal_size=(100, 36),
        run_before=go,
    )

from __future__ import annotations

from pathlib import Path

import pytest
from textual.command import CommandPalette
from textual.widgets import Input, OptionList, Static

from brainkm.tui.app import BrainkmConfigureApp
from brainkm.tui.screens.config_editor import ConfigEditorScreen
from brainkm.tui.widgets.command_palette import (
    _COMMAND_TO_SCREEN,
    BrainkmCommandProvider,
    enumerate_cli_commands,
)
from brainkm.tui.widgets.confirm_modal import ConfirmDiscardModal


def test_enumerate_cli_commands_finds_grouped_and_flat_commands() -> None:
    """Regression test: Typer vendors its own Click fork
    (`typer._click.core.Command`), so a naive `isinstance(cmd, click.Group)`
    check (as sketched in the original plan doc) silently fails to recurse
    into sub-groups like `graph`/`bench`/`review`/`ollama`/`groq`. This must
    use duck-typing (`hasattr(cmd, "commands")`) instead.
    """
    commands = enumerate_cli_commands()
    names = {c["name"] for c in commands}

    assert "version" in names
    assert "configure" in names
    # Sub-group commands must be discovered too, not just the group name.
    assert "graph sync" in names
    assert "graph status" in names
    assert "bench run" in names
    assert "review approve" in names
    assert "ollama doctor" in names
    assert "groq doctor" in names
    # Group names themselves are never leaf commands.
    assert "graph" not in names
    assert "bench" not in names


async def test_command_palette_opens_on_slash(tui_project: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(130, 55)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("slash")
        await pilot.pause(0.3)
        assert any(isinstance(s, CommandPalette) for s in app.screen_stack)
        await pilot.press("escape")


async def test_command_palette_registers_brainkm_provider(tui_project: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    assert BrainkmCommandProvider in app.COMMANDS


async def test_command_palette_navigation_hit_switches_screen(tui_project: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(130, 55)) as pilot:
        await pilot.pause(0.3)
        await pilot.press("slash")
        await pilot.pause(0.3)

        for char in "Config Editor":
            await pilot.press(*([char] if char != " " else ["space"]))
        await pilot.pause(0.3)
        await pilot.press("enter")
        await pilot.pause(0.5)

        assert isinstance(app.screen, ConfigEditorScreen)


def test_review_cli_commands_route_to_dashboard() -> None:
    """Review queue lives on the Dashboard, not Actions."""
    assert _COMMAND_TO_SCREEN["review list"] == "dashboard"
    assert _COMMAND_TO_SCREEN["review approve"] == "dashboard"
    assert _COMMAND_TO_SCREEN["review reject"] == "dashboard"


@pytest.mark.parametrize("size", [(80, 24), (120, 40)])
async def test_search_and_contextual_help_preserve_config_draft(tui_project: Path, size) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=size) as pilot:
        await pilot.press("c")
        await pilot.pause(0.6)
        config = app.screen
        key = config.query_one("#field-groq-api-key", Input)
        key.value = "gsk_test_draft"
        await pilot.pause()
        assert config.is_dirty

        await pilot.press("question_mark")
        await pilot.pause()
        guide = app.screen
        content = guide.query_one("#reference-content")
        text = str(content.query_one(Static).render())
        assert "F1 Capture" in text and "F1 Inspection" not in text
        assert "Y  Approve" not in text
        close = guide.query_one("#reference-close")
        assert guide.can_view_entire(close)
        await pilot.press("end")
        await pilot.pause()
        assert guide.can_view_entire(close)
        await pilot.click("#reference-close")
        assert app.screen is config

        await pilot.press("ctrl+p", *"version")
        await pilot.pause(0.5)
        assert isinstance(app.screen, CommandPalette)
        assert "CLI reference · brainkm version" in visible_text(app)
        await pilot.press("enter")
        await pilot.pause()
        assert "brainkm version --help" in visible_text(app)
        await pilot.press("escape")
        assert app.screen is config and key.value == "gsk_test_draft"

        await pilot.press("slash", *"quit")
        await pilot.pause(0.5)
        assert "Action · Quit" in visible_text(app)
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmDiscardModal)
        await pilot.press("escape")
        assert app.screen is config and config.is_dirty
        assert key.value == "gsk_test_draft"
        assert not (tui_project / ".env").exists()


def visible_text(app: BrainkmConfigureApp) -> str:
    return "\n".join(strip.text for strip in app.screen._compositor.render_strips())


@pytest.mark.parametrize("size", [(80, 24), (120, 40)])
async def test_search_distinguishes_graph_action_from_cli_alias(tui_project: Path, size) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=size) as pilot:
        await pilot.press("slash", *"graph", "space", *"status")
        await pilot.pause(0.5)
        text = visible_text(app)
        assert "Action · Graph Status" in text
        assert "Navigate · brainkm graph status" in text
        results = app.screen.query_one(OptionList)
        results.highlighted = next(
            index
            for index in range(results.option_count)
            if "Action · Graph Status" in str(results.get_option_at_index(index).prompt)
        )
        await pilot.press("enter")
        await pilot.pause(0.5)
        assert "diagnostics" in app.screen.classes
        assert app.screen.can_view_entire(app.screen.query_one("#graph-panel"))

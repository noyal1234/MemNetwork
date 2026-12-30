"""Tests for the Config Editor screen — load, edit, validate, save."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from textual.widgets import Button, Input, Switch

from brainkm.tui.app import BrainkmConfigureApp
from brainkm.tui.screens.config_editor import TASKS
from brainkm.tui.widgets.config_form import SECTION_FIELDS, ConfigForm


async def test_loading_config_does_not_mark_it_dirty(tui_project: Path) -> None:
    """Regression test: mounting Select/Switch widgets with their initial
    value fires a Textual `Changed` event even without user interaction.
    Opening the Config Editor must not immediately enable Save.
    """
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 60)) as pilot:
        app.switch_screen("config")
        await pilot.pause(0.6)
        screen = app.screen
        assert screen._dirty is False
        assert screen.query_one("#btn-save", Button).disabled is True


async def test_editing_a_field_enables_save(tui_project: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 60)) as pilot:
        app.switch_screen("config")
        await pilot.pause(0.6)
        screen = app.screen

        switch = screen.query_one("#field-ollama-auto_select_model", Switch)
        switch.toggle()
        await pilot.pause(0.3)

        assert screen._dirty is True
        assert screen.query_one("#btn-save", Button).disabled is False


async def test_save_writes_edited_value_to_the_right_project(tui_project: Path) -> None:
    """Regression test: saving must write to *this* project's config.json,
    not to cwd's `.brain/config.json` (see test_app.py project_dir binding
    regression test for the root cause this guards against).
    """
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 60)) as pilot:
        app.switch_screen("config")
        await pilot.pause(0.6)
        screen = app.screen

        switch = screen.query_one("#field-ollama-auto_select_model", Switch)
        assert switch.value is False  # default
        switch.toggle()
        await pilot.pause(0.3)

        screen._save_config()
        await pilot.pause(0.8)

        cfg_path = tui_project / ".brain" / "config.json"
        saved = json.loads(cfg_path.read_text())
        assert saved["ollama"]["auto_select_model"] is True
        assert screen._dirty is False
        assert screen.query_one("#btn-save", Button).disabled is True


def test_capture_section_includes_auto_observe() -> None:
    keys = {f["key"] for f in SECTION_FIELDS["capture"]}
    assert "auto_observe" in keys
    assert "cloud_distill_acknowledged" in keys
    field = next(f for f in SECTION_FIELDS["capture"] if f["key"] == "auto_observe")
    assert field["type"] == "bool"


async def test_save_auto_observe_toggle(tui_project: Path) -> None:
    """Config Editor must expose and persist capture.auto_observe."""
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 60)) as pilot:
        app.switch_screen("config")
        await pilot.pause(0.6)
        screen = app.screen

        switch = screen.query_one("#field-capture-auto_observe", Switch)
        assert switch.value is False  # schema default
        switch.toggle()
        await pilot.pause(0.3)

        screen._save_config()
        await pilot.pause(0.8)

        saved = json.loads((tui_project / ".brain" / "config.json").read_text())
        assert saved["capture"]["auto_observe"] is True


async def test_invalid_value_disables_save_and_shows_error(tui_project: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 60)) as pilot:
        app.switch_screen("config")
        await pilot.pause(0.6)
        screen = app.screen

        field = screen.query_one("#field-budget-total_tokens", Input)
        field.value = "999999"  # exceeds BudgetConfig.total_tokens le=8000
        await pilot.pause(0.3)

        assert screen._validation_error is not None
        assert screen.query_one("#btn-save", Button).disabled is True


async def test_groq_api_key_written_to_env_not_config(tui_project: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 60)) as pilot:
        app.switch_screen("config")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        screen = app.screen

        key_input = screen.query_one("#field-groq-api-key", Input)
        key_input.value = "gsk_test_secret_value"
        await pilot.pause()
        assert not screen.query_one("#btn-save", Button).disabled
        await pilot.click("#btn-save")
        await app.workers.wait_for_complete()
        await pilot.pause()

        env_path = tui_project / ".env"
        assert env_path.is_file()
        assert "GROQ_API_KEY=gsk_test_secret_value" in env_path.read_text()

        cfg_path = tui_project / ".brain" / "config.json"
        saved_text = cfg_path.read_text()
        assert "gsk_test_secret_value" not in saved_text


async def test_discard_reload_does_not_duplicate_form_ids(tui_project: Path) -> None:
    """Regression test: Textual 8 remove_children()/mount() are async; reloading
    config (Discard, or revisiting the screen) without awaiting removal raised
    DuplicateIds for form-capture.
    """
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 60)) as pilot:
        app.switch_screen("config")
        await pilot.pause(0.6)

        await pilot.click("#btn-discard")
        await pilot.pause(0.6)

        app.switch_screen("dashboard")
        await pilot.pause(0.2)
        app.switch_screen("config")
        await pilot.pause(0.6)

        screen = app.screen
        forms = screen.query("#config-forms ConfigForm")
        ids = [form.id for form in forms]
        assert len(ids) == len(set(ids)), f"duplicate form ids: {ids}"


async def test_distill_status_line_renders(tui_project: Path) -> None:
    from textual.widgets import Static

    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 60)) as pilot:
        app.switch_screen("config")
        await pilot.pause(0.8)
        screen = app.screen
        line = screen.query_one("#distill-status-line", Static)
        assert line is not None
        # Drive the apply path synchronously (worker may still be probing).
        screen._apply_distill_status(
            {
                "line": (
                    "Distill readiness: cursor heuristic active (no agent CLI) "
                    "| ollama unreachable | groq unreachable"
                )
            }
        )
        await pilot.pause(0.1)
        # Widget still addressable after update; content lives in Textual internals.
        assert screen.query_one("#distill-status-line", Static) is line


@pytest.mark.parametrize("size", [(80, 24), (120, 40)])
async def test_config_section_picker_and_validation_jump(tui_project: Path, size) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=size) as pilot:
        await pilot.press("c")
        await pilot.pause(0.6)
        screen = app.screen
        scroll = screen.query_one("#config-container")
        seen = []
        for number, sections in enumerate(TASKS.values(), 1):
            await pilot.press(f"f{number}")
            for section in sections:
                await pilot.click(f"#pick-{section}")
                await pilot.pause()
                form = screen.query_one(f"#form-{section}", ConfigForm)
                assert form.size.height >= 5
                assert scroll.can_view_partial(form)
                assert [f for f in screen.query(ConfigForm) if f.display] == [form]
                seen.append(section)
                last = SECTION_FIELDS[section][-1]["key"].replace(".", "__")
                field = form.query_one(f"#field-{section}-{last}")
                field.focus()
                await pilot.pause(0.3)
                assert scroll.can_view_partial(field)
                assert screen.can_view_partial(screen.query_one("#btn-discard"))
        assert sorted(seen) == sorted(SECTION_FIELDS)
        await pilot.press("f3")
        key = screen.query_one("#field-groq-api-key", Input)
        await pilot.click("#jump-key")
        await pilot.pause(0.3)
        assert key.has_focus and scroll.can_view_partial(key)
        if size[0] == 80:
            await pilot.click("#show-changes")
            await pilot.pause()
            await pilot.click("#jump-key")
            for width, height in ((120, 40), (80, 24)):
                await pilot.resize_terminal(width, height)
                await pilot.pause(0.3)
                assert key.has_focus and scroll.can_view_partial(key)
        key.value = "gsk_dummy_draft"
        await pilot.press("f2")
        await pilot.click("#pick-budget")
        total = screen.query_one("#field-budget-total_tokens", Input)
        total.value = "-"
        await pilot.press("f1")
        assert screen.query_one("#btn-save", Button).disabled
        if size[0] == 80:
            await pilot.click("#show-changes")
            await pilot.pause()
            assert screen.can_view_partial(screen.query_one("#changed-fields"))
        assert "gsk_dummy" not in str(screen.query_one("#changed-fields").render())
        await pilot.click("#btn-config-error")
        await pilot.pause()
        assert total.has_focus and total.value == "-"
        assert scroll.can_view_partial(total)
        assert key.value == "gsk_dummy_draft"
        await pilot.press("ctrl+s")
        assert not (tui_project / ".env").exists()


async def test_dirty_navigation_shows_confirm_modal(tui_project: Path) -> None:
    """Leaving a dirty Config editor must ask before discarding edits."""
    from brainkm.tui.screens.dashboard import DashboardScreen
    from brainkm.tui.widgets.confirm_modal import ConfirmDiscardModal

    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 60)) as pilot:
        app.switch_screen("config")
        await pilot.pause(0.6)
        screen = app.screen
        switch = screen.query_one("#field-ollama-auto_select_model", Switch)
        switch.toggle()
        await pilot.pause(0.2)
        assert screen.is_dirty

        app.switch_screen("dashboard")
        await pilot.pause(0.3)
        assert any(isinstance(s, ConfirmDiscardModal) for s in app.screen_stack)

        # Cancel — stay on config
        await pilot.press("escape")
        await pilot.pause(0.3)
        assert isinstance(app.screen, type(screen))
        assert screen.is_dirty

        app.switch_screen("dashboard")
        await pilot.pause(0.3)
        # Discard via modal confirm button
        await pilot.click("#btn-discard-confirm")
        await pilot.pause(0.5)
        assert isinstance(app.screen, DashboardScreen)


async def test_save_row_visible_above_footer_in_short_terminal(
    tui_project: Path,
) -> None:
    """Regression: dock:bottom Save fought Footer and vanished on short screens."""
    from textual.widgets import Footer

    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(100, 24)) as pilot:
        app.switch_screen("config")
        await pilot.pause(0.8)
        screen = app.screen
        buttons = screen.query_one("#config-buttons")
        save = screen.query_one("#btn-save", Button)
        footer = screen.query_one(Footer)
        assert save.size.height >= 1
        assert buttons.size.height >= 3
        assert buttons.region.y >= 0
        # Button bar fully on-screen and ends at/above the Footer.
        assert buttons.region.y + buttons.region.height <= screen.size.height
        assert buttons.region.y + buttons.region.height <= footer.region.y


async def test_groq_requires_explicit_consent_and_persists_withdrawal(tui_project: Path) -> None:
    from textual.widgets import Select

    path = tui_project / ".brain" / "config.json"
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("c")
        await pilot.pause(0.6)
        mode = app.screen.query_one("#field-capture-distill_mode", Select)
        consent = app.screen.query_one("#field-capture-cloud_distill_acknowledged", Switch)
        mode.value = "groq"
        await pilot.pause()
        assert not consent.value
        consent.value = True
        await pilot.pause()
        await pilot.click("#btn-save")
        await pilot.pause(0.5)
        assert json.loads(path.read_text())["capture"]["cloud_distill_acknowledged"]
        consent.value = False
        await pilot.pause()
        await pilot.click("#btn-save")
        await pilot.pause(0.5)
        assert not json.loads(path.read_text())["capture"]["cloud_distill_acknowledged"]

    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("c")
        await pilot.pause(0.6)
        mode = app.screen.query_one("#field-capture-distill_mode", Select)
        consent = app.screen.query_one("#field-capture-cloud_distill_acknowledged", Switch)
        assert mode.value == "groq"
        assert not consent.value
        mode.value = "rules"
        await pilot.pause()
        await pilot.click("#btn-save")
        await pilot.pause(0.5)
        capture = json.loads(path.read_text())["capture"]
        assert capture["distill_mode"] == "rules"
        assert not capture["cloud_distill_acknowledged"]


async def test_navigation_discard_clears_fields_and_key_before_another_save(
    tui_project: Path,
) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    env_path = tui_project / ".env"
    env_path.write_text("OTHER_SETTING=keep\n")
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("c")
        await pilot.pause(0.6)
        screen = app.screen
        screen.query_one("#field-capture-auto_observe", Switch).toggle()
        screen.query_one("#field-groq-api-key", Input).value = "gsk_discard_this"
        await pilot.pause()
        await pilot.click("#btn-back")
        await pilot.click("#btn-discard-confirm")
        await pilot.pause(0.5)
        await pilot.press("c")
        await pilot.pause(0.5)
        assert not app.screen.query_one("#field-capture-auto_observe", Switch).value
        assert app.screen.query_one("#field-groq-api-key", Input).value == ""
        app.screen.query_one("#field-ollama-auto_select_model", Switch).toggle()
        await pilot.pause()
        await pilot.click("#btn-save")
        await pilot.pause(0.5)
        saved = json.loads((tui_project / ".brain" / "config.json").read_text())
        assert saved["ollama"]["auto_select_model"]
        assert not saved["capture"]["auto_observe"]
        assert env_path.read_text() == "OTHER_SETTING=keep\n"


@pytest.mark.parametrize("original", [b'{"capture":', b'{"budget":{"total_tokens":999999}}'])
async def test_unreadable_settings_block_key_save_until_retry(
    tui_project: Path, original: bytes
) -> None:
    path = tui_project / ".brain" / "config.json"
    path.write_bytes(original)
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("c")
        await pilot.pause(0.6)
        screen = app.screen
        key = screen.query_one("#field-groq-api-key", Input)
        key.value = "gsk_test_blocked"
        await pilot.pause()
        await pilot.click("#btn-save")
        await pilot.pause(0.5)
        assert path.read_bytes() == original
        assert not (tui_project / ".env").exists()
        assert str(path) in str(screen.query_one("#config-load-error").render())
        path.write_text("{}\n")
        await pilot.click("#btn-retry-config")
        await pilot.pause(0.6)
        assert screen.query_one("#field-capture-auto_observe", Switch)
        assert key.value == ""


async def test_quit_confirms_dirty_config_and_cancel_keeps_draft(tui_project: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("c")
        await pilot.pause(0.6)
        screen = app.screen
        switch = screen.query_one("#field-capture-auto_observe", Switch)
        switch.toggle()
        await pilot.pause()
        screen.query_one("#btn-back", Button).focus()
        await pilot.press("q")
        assert app.screen.query_one("#btn-discard-confirm", Button)
        await pilot.press("escape")
        assert app.screen is screen and switch.value
        await pilot.press("q")
        await pilot.click("#btn-discard-confirm")
        await pilot.pause(0.5)
    assert (tui_project / ".brain" / "config.json").read_text() == "{}\n"


async def test_invalid_numeric_edit_stays_visible_and_links_to_field(tui_project: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("c")
        await pilot.pause(0.6)
        field = app.screen.query_one("#field-capture-max_neurons_per_plan", Input)
        for invalid in ("", "-", "999999"):
            field.value = invalid
            await pilot.pause()
            assert field.value == invalid
            assert app.screen.query_one("#btn-save", Button).disabled
            assert str(field.parent.parent.query_one(".field-error").render())
        await pilot.click("#btn-config-error")
        assert field.has_focus
        field.value = "17"
        await pilot.pause()
        assert not app.screen.query_one("#btn-save", Button).disabled


async def test_reverting_fields_clears_dirty_state_but_keeps_key_draft(tui_project: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("c")
        await pilot.pause(0.6)
        screen = app.screen
        switch = screen.query_one("#field-capture-auto_observe", Switch)
        key = screen.query_one("#field-groq-api-key", Input)
        switch.toggle()
        await pilot.pause()
        switch.toggle()
        await pilot.pause()
        assert screen.query_one("#btn-save", Button).disabled
        key.value = "gsk_test_draft"
        await pilot.pause()
        assert not screen.query_one("#btn-save", Button).disabled
        key.value = ""
        await pilot.pause()
        await pilot.click("#btn-back")
        assert app.screen is not screen
        assert not app.screen.query("#btn-discard-confirm")


async def test_save_preserves_config_that_became_invalid_after_loading(tui_project: Path) -> None:
    path = tui_project / ".brain" / "config.json"
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.press("c")
        await pilot.pause(0.6)
        app.screen.query_one("#field-groq-api-key", Input).value = "gsk_test_blocked"
        original = b'{"capture":'
        path.write_bytes(original)
        await pilot.pause()
        await pilot.click("#btn-save")
        await pilot.pause(0.5)
        assert path.read_bytes() == original
        assert not (tui_project / ".env").exists()

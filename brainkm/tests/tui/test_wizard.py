"""Tests for the first-run Wizard screen."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from brainkm.tui.app import BrainkmConfigureApp
from brainkm.tui.screens.wizard import (
    STEP_APIKEY,
    STEP_CLAUDE_CLI,
    STEP_CLIENT,
    STEP_CURSOR_CLI,
    STEP_DISTILL,
    STEP_INSTALL,
    STEP_PROJECT,
    STEP_SEMANTIC,
    STEP_VIZ_LLM,
    STEPS,
    WizardScreen,
    format_client_tips,
    format_install_description,
)


def test_format_install_description_lists_only_selected_apps() -> None:
    single = format_install_description(["cursor"], shared=False)
    assert "Cursor → .cursor/hooks.json" in single
    assert "Claude" not in single
    assert "Codex" not in single
    assert "extra terminal" in single

    shared = format_install_description(["cursor", "antigravity", "codex"], shared=True)
    assert "share one brain" in shared
    assert "Cursor → .cursor/hooks.json" in shared
    assert "Antigravity → .agents/" in shared
    assert "Codex → .codex/config.toml" in shared
    assert "Claude" not in shared


def test_format_client_tips_covers_claude_codex_antigravity() -> None:
    tips = format_client_tips(["cursor", "codex", "claude", "antigravity"])
    assert "Claude Code" in tips
    assert "Codex" in tips
    assert "/hooks" in tips
    assert "serverUrl" in tips
    assert format_client_tips(["cursor"]) == ""


def test_detect_wired_clients_finds_cursor_and_antigravity(tmp_path: Path) -> None:
    from brainkm.services.connect import detect_wired_clients

    assert detect_wired_clients(tmp_path) == []
    (tmp_path / ".cursor").mkdir()
    (tmp_path / ".cursor" / "mcp.json").write_text("{}", encoding="utf-8")
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "hooks.json").write_text("{}", encoding="utf-8")
    assert detect_wired_clients(tmp_path) == ["cursor", "antigravity"]


async def _confirm_project(pilot) -> None:
    await pilot.pause()
    assert pilot.app.screen.query_one("#step-project").display
    await pilot.click("#btn-wizard-run")
    await pilot.pause(0.25)
    assert pilot.app.screen.query_one("#step-client").display


async def _run_option(pilot) -> None:
    await pilot.click("#btn-wizard-run")
    await pilot.app.workers.wait_for_complete()
    await pilot.pause(0.25)


async def _open_optional_setup(pilot) -> None:
    await _run_option(pilot)  # Review
    await _run_option(pilot)  # Install
    assert pilot.app.screen.query_one("#step-done").display
    await pilot.click("#btn-wizard-options")
    await pilot.pause(0.25)
    assert pilot.app.screen.query_one("#step-doctor").display


async def test_wizard_preselects_already_wired_apps(tmp_path: Path) -> None:
    """Re-run must tick Cursor+Antigravity when both are already on disk — not Cursor-only."""
    from textual.widgets import Checkbox

    (tmp_path / ".cursor").mkdir()
    (tmp_path / ".cursor" / "mcp.json").write_text('{"mcpServers":{}}', encoding="utf-8")
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "mcp_config.json").write_text('{"mcpServers":{}}', encoding="utf-8")

    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await _confirm_project(pilot)
        screen = app.screen
        assert STEPS[screen._current_step] == STEP_CLIENT
        assert screen._selected_apps == ["cursor", "antigravity"]
        assert screen._shared_mode is True
        assert screen.query_one("#wizard-app-cursor", Checkbox).value is True
        assert screen.query_one("#wizard-app-antigravity", Checkbox).value is True
        assert screen.query_one("#wizard-app-claude", Checkbox).value is False
        assert screen.query_one("#wizard-app-codex", Checkbox).value is False
        # No "recommended" marketing on Cursor.
        label = str(screen.query_one("#wizard-app-cursor", Checkbox).label)
        assert "recommended" not in label.lower()


async def test_wizard_is_initial_screen_for_fresh_project(tmp_path: Path) -> None:
    """Project stays visible until confirmed."""
    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await pilot.pause(0.3)
        screen = app.screen
        assert screen._current_step == STEPS.index(STEP_PROJECT)
        assert STEPS[screen._current_step] == STEP_PROJECT


async def test_wizard_client_then_install_scaffolds_project(tmp_path: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await _confirm_project(pilot)
        assert STEPS[app.screen._current_step] == STEP_CLIENT

        await pilot.click("#btn-wizard-run")  # confirm default cursor client
        await pilot.pause(0.3)
        assert STEPS[app.screen._current_step] == STEP_INSTALL
        assert app.screen._client == "cursor"

        await pilot.click("#btn-wizard-run")  # runs install
        await pilot.pause(2.0)

        screen = app.screen
        assert STEPS[screen._current_step] == "step-done"
        assert (tmp_path / ".brain").is_dir()
        assert (tmp_path / ".cursor" / "hooks.json").is_file()
        cfg = json.loads((tmp_path / ".brain" / "config.json").read_text(encoding="utf-8"))
        assert cfg["capture"]["auto_observe"] is True
        assert cfg["mcp"]["transport"] == "stdio"


async def test_wizard_claude_client_install(tmp_path: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await _confirm_project(pilot)
        screen = app.screen
        assert STEPS[screen._current_step] == STEP_CLIENT

        from textual.widgets import Checkbox

        # Switch from Cursor-only to Claude-only via checkboxes.
        screen.query_one("#wizard-app-cursor", Checkbox).value = False
        screen.query_one("#wizard-app-claude", Checkbox).value = True
        await pilot.pause(0.1)

        await pilot.click("#btn-wizard-run")
        await pilot.pause(0.3)
        assert screen._client == "claude"
        assert STEPS[screen._current_step] == STEP_INSTALL

        await pilot.click("#btn-wizard-run")
        await pilot.pause(2.0)

        assert (tmp_path / ".brain").is_dir()
        assert (tmp_path / ".claude" / "settings.json").is_file()
        assert (tmp_path / "CLAUDE.md").is_file()
        cfg = json.loads((tmp_path / ".brain" / "config.json").read_text(encoding="utf-8"))
        assert cfg["capture"]["auto_observe"] is True


async def test_wizard_multi_app_uses_shared_http(tmp_path: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await _confirm_project(pilot)
        screen = app.screen
        from textual.widgets import Checkbox

        screen.query_one("#wizard-app-claude", Checkbox).value = True
        await pilot.click("#btn-wizard-run")
        await pilot.pause(0.3)
        assert screen._shared_mode is True
        assert screen._selected_apps == ["cursor", "claude"]

        await pilot.click("#btn-wizard-run")
        await pilot.pause(2.5)

        cfg = json.loads((tmp_path / ".brain" / "config.json").read_text(encoding="utf-8"))
        assert cfg["mcp"]["transport"] == "http"
        assert cfg["capture"]["auto_observe"] is True
        assert (tmp_path / ".cursor" / "mcp.json").is_file()
        assert (tmp_path / ".mcp.json").is_file()


async def test_wizard_install_description_matches_selected_apps(
    tmp_path: Path,
) -> None:
    """Step 3 copy reflects checkboxes (incl. Codex), not a hardcoded trio."""
    from textual.widgets import Checkbox, Static

    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await _confirm_project(pilot)
        screen = app.screen
        assert STEPS[screen._current_step] == STEP_CLIENT

        screen.query_one("#wizard-app-antigravity", Checkbox).value = True
        screen.query_one("#wizard-app-codex", Checkbox).value = True
        await pilot.click("#btn-wizard-run")
        await pilot.pause(0.3)

        assert screen._selected_apps == ["cursor", "antigravity", "codex"]
        assert screen._shared_mode is True
        assert STEPS[screen._current_step] == STEP_INSTALL

        desc = str(screen.query_one("#wizard-install-description", Static).content)
        assert "Codex → .codex/config.toml" in desc
        assert "Antigravity → .agents/" in desc
        assert "Cursor → .cursor/hooks.json" in desc
        assert "Claude" not in desc


async def test_wizard_distill_mode_selection_writes_config(tmp_path: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await _confirm_project(pilot)
        # client -> install -> doctor -> semantic
        await _open_optional_setup(pilot)
        await _run_option(pilot)  # Hardware doctor
        await _run_option(pilot)  # Default semantic choice

        screen = app.screen
        assert STEPS[screen._current_step] == STEP_DISTILL
        assert screen._distill_mode == "rules"

        from textual.widgets import RadioSet

        radio_set = screen.query_one("#wizard-distill-radio", RadioSet)
        radio_set.focus()
        # Move from offline rules through Cursor to Claude.
        radio_set.action_next_button()
        radio_set.action_next_button()
        radio_set.action_toggle_button()
        await pilot.pause(0.1)

        await pilot.click("#btn-wizard-run")
        await pilot.pause(0.5)

        cfg_path = tmp_path / ".brain" / "config.json"
        saved = json.loads(cfg_path.read_text())
        assert saved["capture"]["distill_mode"] == "claude"
        # Agent CLI is skipped for non-cursor distill → land on API key
        assert STEPS[screen._current_step] == STEP_APIKEY


async def test_wizard_semantic_skip_advances(tmp_path: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await _confirm_project(pilot)
        # client, install, doctor → semantic
        await _open_optional_setup(pilot)
        await _run_option(pilot)  # Hardware doctor

        screen = app.screen
        assert STEPS[screen._current_step] == STEP_SEMANTIC
        await pilot.click("#btn-wizard-skip")
        await pilot.pause(0.3)
        assert STEPS[screen._current_step] == STEP_DISTILL


async def test_wizard_cursor_cli_skip_advances(tmp_path: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await _confirm_project(pilot)
        # client, install, doctor, semantic, distill (explicit cursor)
        await _open_optional_setup(pilot)
        await _run_option(pilot)  # Hardware doctor
        await _run_option(pilot)  # Default semantic choice
        await pilot.click("#radio-distill-cursor")
        await _run_option(pilot)

        screen = app.screen
        assert STEPS[screen._current_step] == STEP_CURSOR_CLI

        await pilot.click("#btn-wizard-skip")
        await pilot.pause(0.2)
        assert STEPS[screen._current_step] == STEP_APIKEY


async def test_wizard_cursor_cli_run_with_mocked_install(tmp_path: Path) -> None:
    from brainkm.services.cursor_advisor import CursorInstallResult, CursorStatus

    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await _confirm_project(pilot)
        await _open_optional_setup(pilot)
        await _run_option(pilot)  # Hardware doctor
        await _run_option(pilot)  # Default semantic choice
        await pilot.click("#radio-distill-cursor")
        await _run_option(pilot)

        screen = app.screen
        assert STEPS[screen._current_step] == STEP_CURSOR_CLI

        with (
            patch(
                "brainkm.services.cursor_advisor.probe_cursor_agent",
                side_effect=[
                    CursorStatus(found=False),
                    CursorStatus(
                        found=True,
                        bin_path="/tmp/fake-agent",
                        bin_name="agent",
                    ),
                    CursorStatus(
                        found=True,
                        bin_path="/tmp/fake-agent",
                        bin_name="agent",
                    ),
                ],
            ),
            patch(
                "brainkm.services.cursor_advisor.install_cursor_agent_cli",
                return_value=CursorInstallResult(
                    ok=True,
                    found=True,
                    bin_path="/tmp/fake-agent",
                    stdout_tail="ok",
                ),
            ),
        ):
            await pilot.click("#btn-wizard-run")
            await pilot.pause(1.5)

        assert STEPS[screen._current_step] == STEP_APIKEY


async def test_wizard_claude_cli_step_auto_skipped_when_claude_not_selected(
    tmp_path: Path,
) -> None:
    """Default apps=["cursor"]: Claude CLI step is irrelevant and auto-skipped."""
    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await _confirm_project(pilot)
        # client, install, doctor, semantic, distill (explicit cursor)
        await _open_optional_setup(pilot)
        await _run_option(pilot)  # Hardware doctor
        await _run_option(pilot)  # Default semantic choice
        await pilot.click("#radio-distill-cursor")
        await _run_option(pilot)

        screen = app.screen
        assert STEPS[screen._current_step] == STEP_CURSOR_CLI
        await pilot.click("#btn-wizard-skip")
        await pilot.pause(0.2)

        # Claude Code CLI step is auto-skipped since "claude" isn't a selected app.
        assert STEPS[screen._current_step] == STEP_APIKEY


async def test_wizard_claude_cli_run_with_mocked_install(tmp_path: Path) -> None:
    from brainkm.services.claude_advisor import ClaudeCliInstallResult, ClaudeCliStatus

    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await _confirm_project(pilot)
        from textual.widgets import Checkbox

        screen = app.screen
        assert STEPS[screen._current_step] == STEP_CLIENT
        screen.query_one("#wizard-app-claude", Checkbox).value = True

        # client, install, doctor, semantic, distill, cursor-cli (skip) → claude-cli
        await _open_optional_setup(pilot)
        await _run_option(pilot)  # Hardware doctor
        await _run_option(pilot)  # Default semantic choice
        await pilot.click("#radio-distill-cursor")
        await _run_option(pilot)
        await pilot.click("#btn-wizard-skip")
        await pilot.pause(0.2)

        assert STEPS[screen._current_step] == STEP_CLAUDE_CLI

        with (
            patch(
                "brainkm.services.claude_advisor.probe_claude_cli",
                side_effect=[
                    ClaudeCliStatus(found=False),
                    ClaudeCliStatus(found=True, bin_path="/tmp/fake-claude"),
                ],
            ),
            patch(
                "brainkm.services.claude_advisor.install_claude_cli",
                return_value=ClaudeCliInstallResult(
                    ok=True,
                    found=True,
                    bin_path="/tmp/fake-claude",
                    stdout_tail="ok",
                ),
            ),
        ):
            await pilot.click("#btn-wizard-run")
            await pilot.pause(1.5)

        assert STEPS[screen._current_step] == STEP_APIKEY


async def test_wizard_skip_advances_without_running(tmp_path: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await _confirm_project(pilot)
        assert STEPS[app.screen._current_step] == STEP_CLIENT

        await pilot.click("#btn-wizard-skip")
        await pilot.pause(0.2)
        assert STEPS[app.screen._current_step] == STEP_INSTALL


def test_wizard_step_ids_are_unique() -> None:
    assert len(STEPS) == len(set(STEPS))
    assert STEP_PROJECT in STEPS
    assert STEP_CLIENT in STEPS
    assert STEP_INSTALL in STEPS
    assert STEP_SEMANTIC in STEPS
    assert STEP_DISTILL in STEPS
    assert STEP_CURSOR_CLI in STEPS
    assert STEP_VIZ_LLM in STEPS
    assert STEPS.index(STEP_CLIENT) == STEPS.index(STEP_PROJECT) + 1
    assert STEPS.index(STEP_INSTALL) == STEPS.index(STEP_CLIENT) + 1
    assert STEPS.index(STEP_SEMANTIC) == STEPS.index("step-doctor") + 1
    assert STEPS.index(STEP_DISTILL) == STEPS.index(STEP_SEMANTIC) + 1
    assert STEPS.index(STEP_CURSOR_CLI) == STEPS.index(STEP_DISTILL) + 1
    assert STEPS[-2] == STEP_VIZ_LLM
    assert STEPS[-1] == "step-done"


async def test_wizard_viz_llm_skip_advances(tmp_path: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await pilot.pause(0.3)
        screen = app.screen
        screen._current_step = STEPS.index(STEP_VIZ_LLM)
        screen._update_step_visibility()
        await pilot.pause(0.1)

        await pilot.click("#btn-wizard-skip")
        await pilot.pause(0.2)
        assert screen._current_step == STEPS.index("step-done")


async def test_wizard_viz_llm_run_uses_prefetch_mock(tmp_path: Path) -> None:
    from brainkm.services.webllm_prefetch import PrefetchResult

    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(140, 70)) as pilot:
        await pilot.pause(0.3)
        (tmp_path / ".brain").mkdir(exist_ok=True)
        (tmp_path / ".brain" / "config.json").write_text("{}", encoding="utf-8")

        screen = app.screen
        screen._current_step = STEPS.index(STEP_VIZ_LLM)
        screen._update_step_visibility()
        await pilot.pause(0.1)

        fake = PrefetchResult(
            model_id="Llama-3.2-1B-Instruct-q4f16_1-MLC",
            cache_dir=tmp_path / "cache",
            files_downloaded=3,
            files_skipped=0,
            bytes_downloaded=1024 * 1024,
            already_cached=False,
        )
        with patch(
            "brainkm.services.webllm_prefetch.prefetch_webllm_model",
            return_value=fake,
        ):
            await pilot.click("#btn-wizard-run")
            await pilot.pause(1.5)

        cfg = json.loads((tmp_path / ".brain" / "config.json").read_text())
        assert cfg["viz"]["webllm_model"] == "Llama-3.2-1B-Instruct-q4f16_1-MLC"
        assert screen._current_step == STEPS.index("step-done")


async def test_visiting_dashboard_does_not_initialize_fresh_project(tmp_path: Path) -> None:
    for launch in range(2):
        app = BrainkmConfigureApp(project_dir=tmp_path)
        async with app.run_test(size=(100, 36)) as pilot:
            await pilot.pause(0.3)
            assert isinstance(app.screen, WizardScreen)
            if launch == 0:
                await pilot.press("d")
                await pilot.pause(0.6)
                assert not (tmp_path / ".brain").exists()


async def test_wizard_requires_a_client_choice(tmp_path: Path) -> None:
    from textual.widgets import Checkbox

    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(80, 24)) as pilot:
        await _confirm_project(pilot)
        app.screen.query_one("#wizard-app-cursor", Checkbox).value = False
        for action in ("run", "skip"):
            await pilot.click(f"#btn-wizard-{action}")
            assert app.screen.query_one("#step-client").display
            status = app.screen.query_one("#wizard-client-status")
            assert "Select at least one" in str(status.render())
        assert not (tmp_path / ".brain").exists()


@pytest.mark.parametrize("shared", [False, True])
async def test_skipped_wizard_offers_resume_instead_of_install_success(
    tmp_path: Path,
    shared: bool,
) -> None:
    from textual.widgets import Button, Checkbox

    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await _confirm_project(pilot)
        if shared:
            app.screen.query_one("#wizard-app-claude", Checkbox).value = True
        await pilot.click("#btn-wizard-run")
        await pilot.click("#btn-wizard-skip")
        await pilot.pause()
        assert app.screen.query_one("#step-done").display
        assert "skipped" in str(app.screen.query_one("#wizard-done-description").render()).lower()
        assert not app.screen.query_one("#btn-wizard-start-serve", Button).display
        assert not list(tmp_path.iterdir())
        await pilot.click("#btn-wizard-run")
        assert app.screen.query_one("#step-install").display


async def test_wizard_back_uses_same_filtered_sequence(tmp_path: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await _confirm_project(pilot)
        await _open_optional_setup(pilot)
        for _ in range(2):
            await pilot.click("#btn-wizard-skip")
            await pilot.pause(0.23)
        assert app.screen.query_one("#step-distill").display
        await pilot.click("#btn-wizard-skip")
        assert app.screen.query_one("#step-apikey").display
        await pilot.click("#btn-wizard-back")
        assert app.screen.query_one("#step-distill").display


async def test_compact_wizard_keeps_client_choices_and_navigation_visible(tmp_path: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(80, 24)) as pilot:
        await _confirm_project(pilot)
        screen = app.screen
        for selector in (
            "#wizard-progress",
            "#step-client .step-title",
            "#wizard-app-codex",
            "#btn-wizard-run",
        ):
            assert screen.can_view_entire(screen.query_one(selector)), selector
        assert not screen.log_panel.display


async def test_failed_wizard_install_can_resume_from_completion(tmp_path: Path) -> None:
    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await _confirm_project(pilot)
        await pilot.click("#btn-wizard-run")
        await pilot.pause(0.23)
        with patch("brainkm.services.install.run_install", side_effect=OSError("disk full")):
            await pilot.click("#btn-wizard-run")
            await pilot.pause(0.4)
        assert "disk full" in str(app.screen.query_one("#wizard-install-status").render())
        await pilot.click("#btn-wizard-skip")
        await pilot.pause()
        description = app.screen.query_one("#wizard-done-description")
        assert "Installation failed." in str(description.render())
        await pilot.click("#btn-wizard-run")
        assert app.screen.query_one("#step-install").display


async def test_verified_shared_setup_renders_literal_start_instructions(tmp_path: Path) -> None:
    from textual.widgets import Button, Checkbox

    app = BrainkmConfigureApp(project_dir=tmp_path)
    async with app.run_test(size=(120, 40)) as pilot:
        await _confirm_project(pilot)
        app.screen.query_one("#wizard-app-claude", Checkbox).value = True
        await pilot.click("#btn-wizard-run")
        await pilot.pause(0.23)
        await pilot.click("#btn-wizard-run")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app.screen.query_one("#step-done").display
        status = str(app.screen.query_one("#wizard-done-description").render())
        assert "wiring verified" in status
        instructions = str(app.screen.query_one("#wizard-done-next-steps").render())
        assert "[Start Brain]" in instructions
        assert "One running server serves every chat" in instructions
        assert not app.screen.query_one("#btn-wizard-start-serve", Button).disabled


@pytest.mark.parametrize("consent", [False, True])
async def test_wizard_groq_selection_uses_explicit_consent(
    tui_project: Path,
    consent: bool,
) -> None:
    from textual.widgets import Checkbox

    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=(120, 48)) as pilot:
        await pilot.press("w")
        await _confirm_project(pilot)
        await _open_optional_setup(pilot)
        for _ in range(2):
            await pilot.click("#btn-wizard-skip")
            await pilot.pause(0.23)
        await pilot.click("#radio-distill-groq")
        checkbox = app.screen.query_one("#wizard-groq-consent", Checkbox)
        assert checkbox.display and not checkbox.value
        if consent:
            await pilot.click("#wizard-groq-consent")
        await pilot.click("#btn-wizard-run")
        await pilot.pause(0.6)
        saved = json.loads((tui_project / ".brain" / "config.json").read_text())
        assert saved["capture"]["distill_mode"] == "groq"
        assert saved["capture"]["cloud_distill_acknowledged"] is consent


@pytest.mark.parametrize("size,shared", [((60, 20), True), ((80, 24), True), ((120, 40), False)])
async def test_four_stage_onboarding(tmp_path: Path, size, shared: bool) -> None:
    from textual.widgets import Button

    app = BrainkmConfigureApp(project_dir=tmp_path)
    with patch.object(WizardScreen, "_annotate_distill_radios") as probe:
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            screen = app.screen
            assert screen.query_one("#step-project").display
            assert screen.can_view_entire(screen.query_one("#wizard-project-path"))
            assert not list(tmp_path.iterdir())
            await _confirm_project(pilot)
            if shared:
                await pilot.click("#wizard-app-claude")
            for name in ("cursor", "claude", "antigravity", "codex"):
                box = screen.query_one(f"#wizard-app-{name}")
                assert screen.can_view_entire(box)
                assert box.content_size.height >= 1
            await _run_option(pilot)
            assert screen.query_one("#step-install").display
            assert not list(tmp_path.iterdir())
            for name in ("run", "skip", "back", "log"):
                button = screen.query_one(f"#btn-wizard-{name}", Button)
                assert screen.can_view_entire(button)
                assert button.content_size.width >= button.label.cell_length
            await pilot.click("#btn-wizard-log")
            await pilot.pause()
            assert screen.can_view_partial(screen.log_panel.rich_log)
            await pilot.press("escape")
            assert app.screen is screen and screen.query_one("#step-install").display
            await _run_option(pilot)
            assert screen.query_one("#step-done").display
            assert screen._install_outcome == "verified"
            assert screen.query_one("#btn-wizard-start-serve").display == shared
            assert screen.can_view_entire(screen.query_one("#btn-wizard-options"))
            probe.assert_not_called()
            await pilot.click("#btn-wizard-options")
            assert screen.query_one("#step-doctor").display
            await pilot.pause(0.25)
            await pilot.click("#btn-wizard-options")
            assert screen.query_one("#step-done").display

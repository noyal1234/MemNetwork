"""Unit tests for TUI theme helpers (ANSI-16 fallback)."""

from __future__ import annotations

import pytest
from textual.color import Color
from textual.widgets import Button

from brainkm.tui.app import BrainkmConfigureApp
from brainkm.tui.theme import (
    ANSI16,
    DARK,
    active_tokens,
    detect_color_depth,
    theme_css_variables,
    use_ansi16_palette,
)


def test_detect_truecolor(monkeypatch) -> None:
    monkeypatch.setenv("COLORTERM", "truecolor")
    monkeypatch.delenv("BRAINKM_TUI_ANSI16", raising=False)
    assert detect_color_depth() == 24
    assert use_ansi16_palette() is False
    assert active_tokens() is DARK


def test_force_ansi16(monkeypatch) -> None:
    monkeypatch.setenv("BRAINKM_TUI_ANSI16", "1")
    monkeypatch.setenv("COLORTERM", "truecolor")
    monkeypatch.setenv("TERM", "xterm-256color")
    assert use_ansi16_palette() is True
    assert active_tokens() is ANSI16
    css = theme_css_variables()
    assert css["bk-error"] == "ansi_bright_red"
    assert css["bk-primary"] == "ansi_bright_magenta"


def contrast(foreground: Color, background: Color) -> float:
    def luminance(color: Color) -> float:
        rgb = [channel / 255 for channel in color.rgb]
        linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb]
        return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722)))

    low, high = sorted((luminance(foreground), luminance(background)))
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("ansi", [False, True])
def test_theme_text_contrast(ansi) -> None:
    tokens = ANSI16 if ansi else DARK

    def color(key: str) -> Color:
        return Color.parse(("ansi_" if ansi else "") + tokens[key])

    for fg in ("text", "text_muted", "outline", "primary", "success", "error", "accent", "warning"):
        for bg in ("surface", "surface_alt", "surface_container", "surface_high"):
            assert contrast(color(fg), color(bg)) >= 4.5, (fg, bg, ansi)
    assert contrast(color("focus_text"), color("primary_container")) >= 4.5
    assert contrast(color("surface"), color("error")) >= 4.5


@pytest.mark.parametrize("size", [(80, 24), (120, 40)])
@pytest.mark.parametrize("ansi", [False, True])
async def test_focus_and_palette_across_screens(tui_project, monkeypatch, size, ansi) -> None:
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setenv("COLORTERM", "truecolor")
    monkeypatch.setenv("BRAINKM_TUI_ANSI16", "1" if ansi else "0")
    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=size) as pilot:
        await pilot.pause()
        assert app.native_ansi_color == ansi
        for key, selector in (
            ("d", "#home-graph"),
            ("c", "#task-Capture"),
            ("a", "#btn-graph-status"),
            ("w", "#btn-wizard-run"),
            ("question_mark", "#reference-close"),
        ):
            await pilot.press(key)
            await pilot.pause(0.4)
            screen = app.screen
            button = screen.query_one(selector, Button)
            for _ in range(12):
                if screen.focused is button:
                    break
                await pilot.press("tab")
                await pilot.pause()
                if screen.focused:
                    assert screen.can_view_partial(screen.focused), screen.focused
            assert button.has_focus and screen.can_view_entire(button), selector
            assert "underline" in str(button.styles.text_style)
            assert contrast(button.styles.color, button.styles.background) >= 4.5, selector
            assert (button.styles.background.ansi is not None) == ansi, selector
        await pilot.press("escape")
        await pilot.press("slash")
        await pilot.pause(0.35)
        await pilot.press(*"version")
        await pilot.pause(0.35)
        assert app.screen.focused is not None
        assert app.screen.region.contains_region(app.screen.focused.region)
        rows = "\n".join(strip.text for strip in app.screen._compositor.render_strips())
        assert "version" in rows and "CLI reference · brainkm version" in rows


@pytest.mark.parametrize("size", [(60, 20), (80, 24), (100, 36), (120, 40), (160, 50)])
async def test_layout_a_toolbars_and_keyboard_focus(tui_project, size) -> None:
    from textual.widgets import Input

    app = BrainkmConfigureApp(project_dir=tui_project)
    async with app.run_test(size=size) as pilot:
        for shortcut, labels in (
            ("d", ["D Home" if size[0] == 60 else "D Dashboard", "/ Search", "? Help"]),
            ("c", ["F1 Capture", "F4 Advanced", "Save", "Discard"]),
            ("a", ["F1 Inspection", "F4 Removal", "OUTPUT"]),
            ("w", ["1 Project", "4 Verify", "Continue"]),
        ):
            await pilot.press(shortcut)
            await pilot.pause(0.4)
            screen = app.screen
            rows = "\n".join(strip.text for strip in screen._compositor.render_strips())
            for label in labels:
                assert label in rows, (size, shortcut, label)
            await pilot.press("tab")
            await pilot.pause()
            assert screen.focused is not None and screen.can_view_partial(screen.focused)
            if shortcut == "c":
                await pilot.press("f2")
                await pilot.click("#pick-budget")
                field = screen.query_one("#field-budget-total_tokens", Input)
                field.value = "-"
                await pilot.pause()
                jump = screen.query_one("#btn-config-error", Button)
                assert screen.can_view_entire(jump)
                await pilot.click("#btn-discard")
                await pilot.pause(0.5)

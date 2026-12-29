"""Color palette and theme tokens for the brainkm TUI.

Cyber-Industrial dark palette — violet/obsidian surfaces with true red for
error/offline states. When the terminal reports only 16 colors, ANSI-safe
palette slots are supplied directly to Textual.

Status value colors (StatusPanel ``value--*``):
  success / ok   — healthy, connected, match, fresh
  error          — unreachable, fail, Groq rate limit
  warning        — stale, mismatch, pending review
  accent #FFB000 — LLM model identifiers
  info           — factual system info (RAM, GPU, tier); body text, not muted
  muted          — secondary / n/a / loading placeholders
"""

from __future__ import annotations

import os

# ---------------------------------------------------------------------------
# Design tokens (truecolor / 256-color dark theme)
# ---------------------------------------------------------------------------

DARK = {
    "primary": "#d2bbff",
    "primary_container": "#6834c4",
    "focus_text": "#ffffff",
    "primary_muted": "#5a00c6",
    "success": "#4ae176",
    "warning": "#ffb95f",
    # Amber highlight for model IDs / important identity labels (user-picked).
    "accent": "#FFB000",
    "error": "#ff726e",
    "surface": "#15121b",
    "surface_alt": "#1d1a24",
    "surface_container": "#221e28",
    "surface_high": "#2c2833",
    "text": "#e8dfee",
    # Farther from $text so labels/secondary copy read as hierarchy, not body.
    "text_muted": "#9a91a8",
    "outline": "#958da1",
    "border": "#4a4455",
}

# ANSI-16 / limited-color fallback — named colors Textual maps to palette slots.
ANSI16 = {
    "primary": "bright_magenta",
    "primary_container": "bright_magenta",
    "primary_muted": "blue",
    "focus_text": "black",
    "success": "bright_green",
    "warning": "bright_yellow",
    "accent": "bright_yellow",
    "error": "bright_red",
    "surface": "black",
    "surface_alt": "black",
    "surface_container": "black",
    "surface_high": "black",
    "text": "bright_white",
    "text_muted": "bright_white",
    "outline": "bright_white",
    "border": "bright_white",
}


def detect_color_depth() -> int:
    """Best-effort terminal color depth: 24 (truecolor), 8 (256), or 4 (ANSI-16)."""
    if os.environ.get("BRAINKM_TUI_ANSI16") == "1":
        return 4
    colorterm = (os.environ.get("COLORTERM") or "").lower()
    if "truecolor" in colorterm or "24bit" in colorterm:
        return 24
    term = (os.environ.get("TERM") or "").lower()
    if "256color" in term or "256" in term:
        return 8
    if term in {"dumb", ""}:
        return 4
    return 8


def use_ansi16_palette() -> bool:
    """Return True when the TUI should switch to the ANSI-16 token set."""
    return detect_color_depth() <= 4


def active_tokens() -> dict[str, str]:
    """Return the color tokens for the current terminal capability."""
    return ANSI16 if use_ansi16_palette() else DARK


def markup_color(token: str, text: str, *, bold: bool = False) -> str:
    """Wrap ``text`` in Rich markup using an active theme token hex/name."""
    color = active_tokens().get(token, token)
    style = f"bold {color}" if bold else color
    return f"[{style}]{text}[/]"


def theme_css_variables() -> dict[str, str]:
    """Supply brainkm tokens to the stylesheet before Textual parses it."""
    prefix = "ansi_" if use_ansi16_palette() else ""
    return {
        f"bk-{key.replace('_', '-')}": prefix + color
        for key, color in active_tokens().items()
    }


def escape_markup(text: str) -> str:
    """Escape literal ``[`` so Rich/Textual markup doesn't swallow it.

    Rich console markup treats ``[...]`` as style tags. Unknown tags (e.g. a
    literal ``[ Apply ]`` button label) are silently stripped to an empty
    string rather than raising — so any UI text containing an opening
    bracket must be escaped before being passed to a
    ``Static``/``Button``/``RichLog``.

    Only ``[`` needs escaping: Rich's markup parser only treats ``\\[`` as a
    special escape sequence, so escaping ``]`` too would leave a stray
    literal backslash in the rendered output (``]`` on its own is never
    treated as markup).
    """
    return text.replace("[", "\\[")


def bracket_label(text: str) -> str:
    """Build a markup-safe ``[ TEXT ]`` style label."""
    return escape_markup(f"[ {text} ]")


def border_color_pair() -> tuple[str, str]:
    """Return (active, inactive) border colors for wizard step highlight."""
    tokens = active_tokens()
    return tokens["primary_container"], tokens["border"]

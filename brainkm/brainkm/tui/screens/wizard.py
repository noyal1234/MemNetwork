"""Wizard screen — guided first-run setup for brainkm."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from textual import events, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import (
    Button,
    Checkbox,
    Footer,
    Header,
    Input,
    Label,
    RadioButton,
    RadioSet,
    Static,
)
from textual.worker import Worker, WorkerState

from brainkm.db.paths import brain_db_path
from brainkm.services.distill_status import DISTILL_MODE_LABELS, PRIMARY_DISTILL_MODES
from brainkm.tui.theme import escape_markup
from brainkm.tui.widgets.app_pick import AppPickCheckbox, ChoiceRadioButton
from brainkm.tui.widgets.rich_log_panel import RichLogPanel

# ---------------------------------------------------------------------------
# Wizard step IDs
# ---------------------------------------------------------------------------
STEP_PROJECT = "step-project"
STEP_CLIENT = "step-client"
STEP_INSTALL = "step-install"
STEP_DOCTOR = "step-doctor"
STEP_SEMANTIC = "step-semantic"
STEP_DISTILL = "step-distill"
STEP_CURSOR_CLI = "step-cursor-cli"
STEP_CLAUDE_CLI = "step-claude-cli"
STEP_APIKEY = "step-apikey"
STEP_GRAPH = "step-graph"
STEP_VIZ_LLM = "step-viz-llm"
STEP_DONE = "step-done"

STEPS = [
    STEP_PROJECT,
    STEP_CLIENT,
    STEP_INSTALL,
    STEP_DOCTOR,
    STEP_SEMANTIC,
    STEP_DISTILL,
    STEP_CURSOR_CLI,
    STEP_CLAUDE_CLI,
    STEP_APIKEY,
    STEP_GRAPH,
    STEP_VIZ_LLM,
    STEP_DONE,
]

STAGES = {
    STEP_PROJECT: "Project",
    STEP_CLIENT: "Apps",
    STEP_INSTALL: "Review & Install",
    STEP_DONE: "Verify",
}

RUN_LABELS = {
    STEP_PROJECT: "Continue",
    STEP_CLIENT: "Review",
    STEP_INSTALL: "Install",
    STEP_DOCTOR: "Check hardware",
    STEP_SEMANTIC: "Apply choice",
    STEP_DISTILL: "Save mode",
    STEP_CURSOR_CLI: "Set up Cursor CLI",
    STEP_CLAUDE_CLI: "Set up Claude CLI",
    STEP_APIKEY: "Save key",
    STEP_GRAPH: "Sync graph",
    STEP_VIZ_LLM: "Download model",
    STEP_DONE: "Resume Setup",
}

# Plain-language app picker (checkboxes). Primary install client = first selected.
APP_CHECKBOXES: list[tuple[str, str, str]] = [
    ("cursor", "wizard-app-cursor", "Cursor"),
    ("claude", "wizard-app-claude", "Claude Code"),
    ("antigravity", "wizard-app-antigravity", "Antigravity"),
    ("codex", "wizard-app-codex", "Codex"),
]

CLIENT_DISPLAY_NAMES: dict[str, str] = {
    "cursor": "Cursor",
    "claude": "Claude Code",
    "antigravity": "Antigravity",
    "codex": "Codex",
}

# Short wiring lines for Step 3 — only selected apps are shown.
CLIENT_WIRING_HINTS: dict[str, str] = {
    "cursor": "Cursor → .cursor/hooks.json",
    "claude": ("Claude → .claude/settings.json + .mcp.json (not .claude/hooks.json)"),
    "antigravity": "Antigravity → .agents/ (HTTP uses serverUrl)",
    "codex": "Codex → .codex/config.toml + hooks.json (trust /hooks)",
}


def format_install_description(apps: list[str], *, shared: bool) -> str:
    """Plain-language Step 3 copy for the selected coding apps."""
    selected = [a for a in apps if a in CLIENT_WIRING_HINTS] or ["cursor"]
    wiring = "\n".join(CLIENT_WIRING_HINTS[a] for a in selected)
    if shared:
        return (
            "These apps share one brain. Choose Start Brain after installation. "
            "Keep the server running while you work.\n\n"
            f"{wiring}"
        )
    return f"Your app starts the brain automatically. No extra terminal is needed.\n\n{wiring}"


def format_client_tips(apps: list[str]) -> str:
    """Extra post-setup tips for clients that need a trust / coexistence note."""
    tips: list[str] = []
    if "claude" in apps:
        tips.append(
            "Claude Code: hooks live in `.claude/settings.json` "
            "(leave Claude Auto Memory alone). Verify with `brainkm doctor`."
        )
    if "codex" in apps:
        tips.append(
            "Codex: trust this project's `.codex/` layer, then open `/hooks` and "
            "trust brainkm commands — untrusted hooks are skipped."
        )
    if "antigravity" in apps:
        tips.append(
            "Antigravity: HTTP MCP uses `serverUrl` in `.agents/mcp_config.json` (not `url`)."
        )
    if not tips:
        return ""
    return "\n" + "\n".join(tips)


class WizardScreen(Screen):
    """Four-stage setup with an optional customization path after verification."""

    BINDINGS = [
        ("d", "switch_dashboard", "Dashboard"),
        ("escape", "close_log_or_dashboard", "Back"),
    ]

    def __init__(self, project_dir: Path | None = None) -> None:
        super().__init__()
        self._project_dir = project_dir or Path.cwd()
        self._current_step = 0
        self._distill_mode = "rules"
        from brainkm.services.connect import detect_wired_clients

        detected = detect_wired_clients(self._project_dir)
        # Fresh project: soft-default Cursor (simple stdio path). Re-run: mirror disk.
        self._selected_apps: list[str] = list(detected) if detected else ["cursor"]
        self._client = self._selected_apps[0]
        self._shared_mode = len(self._selected_apps) > 1
        self._semantic_enable = False
        self._semantic_rerank = False
        self._detected_apps: list[str] = list(detected)
        self._install_outcome = "pending"
        self._show_log = False

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical(id="wizard-container"):
            yield Static("", id="wizard-progress", classes="wizard-progress")
            with Horizontal(id="wizard-workspace"):
                with VerticalScroll(id="wizard-content"):
                    # --- Step 1: Project directory ---
                    with Vertical(classes="wizard-step", id=STEP_PROJECT):
                        yield Static("Confirm your project directory", classes="step-title")
                        yield Static(
                            "Check the folder below before choosing your coding apps. "
                            "Files are written only when you select Install.",
                            classes="step-description",
                        )
                        yield Static(
                            f"Project: [bold]{escape_markup(str(self._project_dir))}[/]",
                            id="wizard-project-path",
                        )
                        yield Static("", id="wizard-project-status")

                    # --- Step 2: Which apps (plain language) ---
                    with Vertical(classes="wizard-step", id=STEP_CLIENT):
                        yield Static("Which coding apps do you use?", classes="step-title")
                        yield Static(
                            "Select the apps you use. Multiple apps share one brain.",
                            classes="step-description",
                        )
                        with Vertical(id="wizard-app-list"):
                            for kind, widget_id, label in APP_CHECKBOXES:
                                yield AppPickCheckbox(
                                    label,
                                    id=widget_id,
                                    value=(kind in self._selected_apps),
                                )
                        yield Static("", id="wizard-client-status")

                    # --- Step 3: Install scaffolding ---
                    with Vertical(classes="wizard-step", id=STEP_INSTALL):
                        yield Static("Review installation", classes="step-title")
                        yield Static("", id="wizard-plan", markup=False)
                        yield Static(
                            format_install_description(
                                self._selected_apps, shared=self._shared_mode
                            ),
                            id="wizard-install-description",
                            classes="step-description",
                        )
                        yield Static("", id="wizard-install-status")

                    # Optional setup after verification
                    with Vertical(classes="wizard-step", id=STEP_DOCTOR):
                        yield Static("Hardware Doctor (Ollama)", classes="step-title")
                        yield Static(
                            "Detect hardware and recommend an Ollama chat/distill model "
                            "(separate from local retrieval embeddings).",
                            classes="step-description",
                        )
                        yield Static("", id="wizard-doctor-status")

                    # --- Step 5: Semantic quality (retrieval embeddings) ---
                    with Vertical(classes="wizard-step", id=STEP_SEMANTIC):
                        yield Static("Semantic Quality (Optional)", classes="step-title")
                        yield Static(
                            "Local retrieval embeddings (MiniLM) — not an Ollama/chat model.\n"
                            "Doctor recommends; you consent. Default stays hashing (zero-dep).",
                            classes="step-description",
                        )
                        yield Static("", id="wizard-semantic-recommend")
                        yield Static("", id="wizard-semantic-deps")
                        with RadioSet(id="wizard-semantic-radio"):
                            yield ChoiceRadioButton(
                                "Enable MiniLM quality (~90 MB download)",
                                id="radio-semantic-enable",
                            )
                            yield ChoiceRadioButton(
                                "Skip — keep hashing embeddings (recommended on small RAM)",
                                value=True,
                                id="radio-semantic-skip",
                            )
                        yield AppPickCheckbox(
                            "Also enable cross-encoder rerank (slower, more precise)",
                            id="wizard-rerank-check",
                            value=False,
                        )
                        yield Static("", id="wizard-semantic-status")

                    # --- Step 6: Distill mode ---
                    with Vertical(classes="wizard-step", id=STEP_DISTILL):
                        yield Static("Distill Mode", classes="step-title")
                        yield Static(
                            "Choose a transcript backend. Groq requires explicit consent.",
                            classes="step-description",
                        )
                        with RadioSet(id="wizard-distill-radio"):
                            for i, mode in enumerate(PRIMARY_DISTILL_MODES):
                                yield ChoiceRadioButton(
                                    DISTILL_MODE_LABELS[mode],
                                    value=(i == 0),
                                    id=f"radio-distill-{mode}",
                                )
                        consent = AppPickCheckbox(
                            "Allow sending transcript excerpts to Groq",
                            id="wizard-groq-consent",
                        )
                        consent.display = False
                        yield consent
                        yield Static("", id="wizard-distill-status")

                    # --- Step 7: Optional Cursor Agent CLI upgrade ---
                    with Vertical(classes="wizard-step", id=STEP_CURSOR_CLI):
                        yield Static(
                            "Upgrade Cursor Distill (Agent CLI, Optional)",
                            classes="step-title",
                        )
                        yield Static(
                            "Not a separate distill mode. Only upgrades cursor mode when "
                            "agent client is Cursor. Heuristic Cursor distill works without this.",
                            id="wizard-cursor-cli-description",
                            classes="step-description",
                        )
                        yield Static(
                            "1. Install: brainkm cursor install (downloads official script, runs bash safely)\n"  # noqa: E501
                            "2. PATH: ensure ~/.local/bin is on PATH\n"
                            "3. Verify: which agent  ·  brainkm cursor doctor",
                            id="wizard-cursor-cli-checklist",
                            classes="step-description",
                        )
                        yield Static("", id="wizard-cursor-cli-status")

                    # --- Step 8: Optional Claude Code CLI install ---
                    with Vertical(classes="wizard-step", id=STEP_CLAUDE_CLI):
                        yield Static(
                            "Claude Code CLI (Optional)",
                            classes="step-title",
                        )
                        yield Static(
                            "Only relevant when Claude Code is one of your selected apps. "
                            "Installs the `claude` CLI so it can run `/mcp` and pick up "
                            ".mcp.json / hooks written in Step 3.",
                            id="wizard-claude-cli-description",
                            classes="step-description",
                        )
                        yield Static(
                            "1. Install: npm install -g @anthropic-ai/claude-code\n"
                            "2. Verify: which claude\n"
                            "3. Check wiring: brainkm doctor",
                            id="wizard-claude-cli-checklist",
                            classes="step-description",
                        )
                        yield Static("", id="wizard-claude-cli-status")

                    # --- Step 9: API key ---
                    with Vertical(classes="wizard-step", id=STEP_APIKEY):
                        yield Static("API Key (Optional)", classes="step-title")
                        yield Static(
                            "If you chose 'groq', paste your GROQ_API_KEY below.\n"
                            "Cloud distill uses the consent choice on the Distill Mode step.",
                            classes="step-description",
                        )
                        with Horizontal(classes="config-field"):
                            yield Label("GROQ_API_KEY:")
                            yield Input(
                                placeholder="gsk_...",
                                password=True,
                                id="wizard-groq-key",
                            )
                        yield Static("", id="wizard-apikey-status")

                    # --- Step 9: Graph sync ---
                    with Vertical(classes="wizard-step", id=STEP_GRAPH):
                        yield Static("Graph Sync (Optional)", classes="step-title")
                        yield Static(
                            "Run Graphify AST extraction and import into brain.db.",
                            classes="step-description",
                        )
                        yield Static("", id="wizard-graph-status")

                    # --- Step 10: Viz WebLLM prefetch ---
                    with Vertical(classes="wizard-step", id=STEP_VIZ_LLM):
                        yield Static("Viz Chat Model (Optional)", classes="step-title")
                        yield Static(
                            "Prefetch an on-device WebLLM model for `brainkm viz` Ask-your-brain.\n"
                            "Weights go to ~/.cache/brainkm/webllm/. The browser needs\n"
                            "Chrome/Edge + WebGPU; first Ask loads into GPU from your local cache.",
                            classes="step-description",
                        )
                        with RadioSet(id="wizard-viz-llm-radio"):
                            yield ChoiceRadioButton(
                                "Llama 3.2 1B — recommended (~1 GB)",
                                value=True,
                                id="radio-viz-1b",
                            )
                            yield ChoiceRadioButton(
                                "Llama 3.2 3B — best quality (~2 GB)",
                                id="radio-viz-3b",
                            )
                            yield ChoiceRadioButton(
                                "SmolLM2 360M — lightest (~0.3 GB)",
                                id="radio-viz-smol",
                            )
                        yield Static("", id="wizard-viz-llm-status")

                    # --- Done ---
                    with Vertical(classes="wizard-step", id=STEP_DONE):
                        yield Static("Installation summary", classes="step-title")
                        yield Static(
                            "",
                            id="wizard-done-description",
                            classes="step-description",
                        )
                        with Horizontal(id="wizard-done-actions"):
                            yield Button(
                                "Start Brain",
                                id="btn-wizard-start-serve",
                                classes="-primary",
                                disabled=True,
                            )
                        yield Static("", id="wizard-done-serve-status")
                        yield Static("", id="wizard-done-next-steps", markup=False)
                        yield Static(
                            "Optional setup covers hardware, semantic search, distillation, "
                            "CLI helpers, API key, graph sync and the visualization model.",
                            id="wizard-extras-hint",
                        )

                yield Static("", id="wizard-summary", markup=False)
                yield RichLogPanel(title="SETUP LOG", id="wizard-log")

            # --- Navigation buttons ---
            with Horizontal(id="wizard-nav"):
                yield Button("Back", id="btn-wizard-back", disabled=True)
                yield Button("Run Step", id="btn-wizard-run", classes="-primary")
                yield Button("Skip", id="btn-wizard-skip")
                yield Button("Dashboard", id="btn-wizard-finish", disabled=True)
                yield Button("Optional setup", id="btn-wizard-options")
                yield Button("Log", id="btn-wizard-log")
        yield Footer()

    @property
    def log_panel(self) -> RichLogPanel:
        return self.query_one("#wizard-log", RichLogPanel)

    def on_mount(self) -> None:
        self._update_step_visibility()
        self._check_project()
        self.query_one("#btn-wizard-run").focus()

    def on_resize(self, event: events.Resize) -> None:
        self.set_class(event.size.height < 32 or event.size.width < 104, "compact-wizard")
        self._update_log_visibility()
        if self.focused:
            self.call_after_refresh(self.focused.scroll_visible, animate=False)

    def action_close_log_or_dashboard(self) -> None:
        if self._show_log:
            self._show_log = False
            self._update_log_visibility()
            self.query_one("#btn-wizard-log").focus()
        else:
            self.action_switch_dashboard()

    def _update_log_visibility(self) -> None:
        self.log_panel.display = self._show_log
        compact = self.has_class("compact-wizard")
        self.query_one("#wizard-content").display = not (compact and self._show_log)
        self.query_one("#wizard-summary").display = not compact and not self._show_log
        self.query_one("#btn-wizard-log", Button).label = "Close log" if self._show_log else "Log"
        for button in self.query("#wizard-nav Button"):
            if button.id != "btn-wizard-log":
                button.visible = not (compact and self._show_log)

    def _update_summary(self) -> None:
        apps = [
            CLIENT_DISPLAY_NAMES[kind]
            for kind, widget_id, _ in APP_CHECKBOXES
            if self.query_one(f"#{widget_id}", Checkbox).value
        ]
        mode = "Shared HTTP" if len(apps) > 1 else "Automatic stdio" if apps else "Choose an app"
        self.query_one("#wizard-summary", Static).update(
            "SETUP PLAN\n\n"
            + self._project_dir.name
            + "\n\nAPPS\n\n"
            + ("\n".join(apps) or "None selected")
            + f"\n\nCONNECTION\n\n{mode}\n\nINSTALLATION\n\n{self._install_outcome.title()}"
        )

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        if (event.checkbox.id or "").startswith("wizard-app-"):
            self._update_summary()
            count = sum(
                self.query_one(f"#{widget_id}", Checkbox).value
                for _, widget_id, _ in APP_CHECKBOXES
            )
            self.query_one("#wizard-client-status", Static).update(
                "Shared HTTP · Start Brain once for all selected apps."
                if count > 1
                else "Automatic stdio · Your app starts the brain."
                if count
                else "Select at least one coding app."
            )

    def _eligible_steps(self) -> list[str]:
        return [
            step
            for step in STEPS
            if (step != STEP_CLAUDE_CLI or "claude" in self._selected_apps)
            and (
                step != STEP_CURSOR_CLI
                or (self._client == "cursor" and self._distill_mode == "cursor")
            )
        ]

    # ------------------------------------------------------------------
    # Step management
    # ------------------------------------------------------------------

    def _update_step_visibility(self) -> None:
        """Show only the active step; hide the rest."""
        eligible = self._eligible_steps()
        active_step = STEPS[self._current_step]
        progress = self.query_one("#wizard-progress", Static)
        optional = active_step not in STAGES
        if optional:
            extras = [step for step in eligible if step not in STAGES]
            progress.update(
                f"Optional setup   /   {extras.index(active_step) + 1} of {len(extras)}"
            )
        else:
            progress.update(
                "    ".join(
                    f"[bold underline]› {number} {label}[/]"
                    if step == active_step
                    else f"{number} {label}"
                    for number, (step, label) in enumerate(STAGES.items(), 1)
                )
            )
        self._show_log = False
        self._update_log_visibility()
        self._update_summary()
        self.query_one("#wizard-content", VerticalScroll).scroll_home(animate=False, immediate=True)
        for step_id in STEPS:
            self.query_one(f"#{step_id}").display = step_id == active_step

        # Update nav buttons
        back_btn = self.query_one("#btn-wizard-back", Button)
        run_btn = self.query_one("#btn-wizard-run", Button)
        skip_btn = self.query_one("#btn-wizard-skip", Button)
        finish_btn = self.query_one("#btn-wizard-finish", Button)

        back_btn.disabled = self._current_step == 0
        is_done = self._current_step >= len(STEPS) - 1
        resume = is_done and self._install_outcome not in {"installed", "verified"}
        run_btn.label = RUN_LABELS[active_step]
        options = self.query_one("#btn-wizard-options", Button)
        existing = (self._project_dir / ".brain" / "config.json").is_file() and brain_db_path(
            self._project_dir
        ).is_file()
        options.display = optional or (is_done and (not resume or existing))
        options.label = "Summary" if optional else "Optional setup"
        skip_btn.label = "Skip install" if active_step == STEP_INSTALL else "Skip"
        for button in (run_btn, skip_btn, options):
            button.styles.width = max(9, button.label.cell_length + 4)
        if active_step == STEP_INSTALL:
            mode = "Shared HTTP" if self._shared_mode else "Automatic stdio"
            self.query_one("#wizard-plan", Static).update(
                f"{self._project_dir.name}  ·  {mode}  ·  Auto observe on"
            )
        run_btn.display = not is_done or resume
        run_btn.disabled = False
        skip_btn.display = not is_done and active_step != STEP_PROJECT
        skip_btn.disabled = is_done
        finish_btn.display = is_done
        finish_btn.disabled = not is_done

        if not is_done and STEPS[self._current_step] == STEP_SEMANTIC:
            self._refresh_semantic_step()
        if is_done:
            self._refresh_done_step()
            (run_btn if resume else finish_btn).focus()
        elif active_step == STEP_CLIENT:
            self.query_one("#wizard-app-cursor").focus()
        elif active_step == STEP_PROJECT:
            run_btn.focus()
        elif optional:
            # Enter must not trigger the next download or CLI install by accident.
            skip_btn.focus()
        if active_step == STEP_DISTILL:
            self._annotate_distill_radios()

    def _refresh_done_step(self) -> None:
        """Plain-language next steps + enable Start Brain when shared mode."""
        description = self.query_one("#wizard-done-description", Static)
        next_el = self.query_one("#wizard-done-next-steps", Static)
        start_btn = self.query_one("#btn-wizard-start-serve", Button)
        installed = self._install_outcome in {"installed", "verified"}
        self.query_one("#wizard-extras-hint").display = self.query_one(
            "#btn-wizard-options"
        ).display
        self.query_one("#wizard-done-actions").display = installed and self._shared_mode
        start_btn.display = installed and self._shared_mode
        start_btn.disabled = not start_btn.display
        if not installed:
            message = {
                "skipped": "Installation was skipped.",
                "failed": "Installation failed.",
                "pending": "Installation is still pending.",
            }
            description.update(message[self._install_outcome])
            next_el.update("Choose Resume Setup to install the project brain.")
            return

        description.update(
            "Project files and app wiring verified."
            if self._install_outcome == "verified"
            else "Project files installed. Run brainkm doctor to verify app wiring."
        )
        apps = self._selected_apps
        app_labels = " / ".join(CLIENT_DISPLAY_NAMES[a] for a in apps)
        if self._shared_mode:
            instructions = (
                f"Click [Start Brain], then open {app_labels}. "
                "One running server serves every chat while you work."
            )
        else:
            instructions = f"Open {app_labels}. Your app starts the brain automatically."
        next_el.update(instructions + format_client_tips(apps))

    def _refresh_semantic_step(self) -> None:
        """Kick off a threaded Semantic Quality probe (never blocks the UI)."""
        try:
            recommend_el = self.query_one("#wizard-semantic-recommend", Static)
            recommend_el.update("Checking hardware / deps…")
            deps_el = self.query_one("#wizard-semantic-deps", Static)
            deps_el.update("Loading…")
        except Exception:
            pass
        self._do_refresh_semantic_step()

    @work(thread=True, group="wizard-semantic", exclusive=True, exit_on_error=False)
    def _do_refresh_semantic_step(self) -> dict[str, Any]:
        from brainkm.services.semantic import semantic_ready
        from brainkm.services.semantic_advisor import (
            format_semantic_recommend,
            recommend_semantic_profile,
        )

        try:
            rec = recommend_semantic_profile()
            ready = semantic_ready(self._project_dir)
            return {
                "recommend_text": format_semantic_recommend(rec),
                "recommend_enable": bool(rec.recommend_enable),
                "deps_text": (
                    f"Deps: onnx={ready.get('onnxruntime')} "
                    f"tokenizers={ready.get('tokenizers')} "
                    f"hf={ready.get('huggingface_hub')} | "
                    f"cached MiniLM={ready.get('biencoder_cached')} "
                    f"CE={ready.get('cross_encoder_cached')}\n"
                    f"If deps missing: {ready.get('deps_install_hint')}"
                ),
            }
        except Exception as exc:
            return {"error": str(exc)}

    def _apply_semantic_step(self, result: dict[str, Any]) -> None:
        if result.get("error"):
            self.log_panel.log_warning(f"Semantic recommend failed: {result['error']}")
            return
        try:
            recommend_el = self.query_one("#wizard-semantic-recommend", Static)
            recommend_el.update(escape_markup(result.get("recommend_text", "")))
            deps_el = self.query_one("#wizard-semantic-deps", Static)
            deps_el.update(escape_markup(result.get("deps_text", "")))
            recommend_enable = bool(result.get("recommend_enable"))
            if recommend_enable:
                try:
                    enable_btn = self.query_one("#radio-semantic-enable", RadioButton)
                    enable_btn.value = True
                except Exception:
                    pass
            else:
                try:
                    skip_btn = self.query_one("#radio-semantic-skip", RadioButton)
                    skip_btn.value = True
                except Exception:
                    pass
            try:
                check = self.query_one("#wizard-rerank-check", Checkbox)
                check.value = False
                check.disabled = not recommend_enable
            except Exception:
                pass
        except Exception as exc:
            self.log_panel.log_warning(f"Semantic UI update failed: {exc}")

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        if event.radio_set.id == "wizard-distill-radio":
            consent = self.query_one("#wizard-groq-consent", Checkbox)
            consent.display = event.pressed.id == "radio-distill-groq"
            if consent.display:
                self.call_after_refresh(consent.scroll_visible, animate=False)
        if event.radio_set.id != "wizard-semantic-radio":
            return
        try:
            check = self.query_one("#wizard-rerank-check", Checkbox)
            # index 0 = enable MiniLM
            enabling = event.radio_set.pressed_index == 0
            check.disabled = not enabling
            if not enabling:
                check.value = False
        except Exception:
            pass

    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id or ""
        if btn_id != "btn-wizard-log" and any(
            worker.group == "wizard" and not worker.is_finished for worker in self.workers
        ):
            self.notify("Wait for the current operation to finish.", timeout=2)
            return
        if btn_id == "btn-wizard-back":
            self._go_back()
        elif btn_id == "btn-wizard-run":
            self._run_current_step()
        elif btn_id == "btn-wizard-skip":
            self._skip_current_step()
        elif btn_id == "btn-wizard-options":
            self._current_step = STEPS.index(
                STEP_DOCTOR if STEPS[self._current_step] == STEP_DONE else STEP_DONE
            )
            self._update_step_visibility()
        elif btn_id == "btn-wizard-log":
            self._show_log = not self._show_log
            self._update_log_visibility()
            if self._show_log:
                self.log_panel.rich_log.focus()
            else:
                self.query_one("#wizard-content").focus()
        elif btn_id == "btn-wizard-finish":
            self.action_switch_dashboard()
        elif btn_id == "btn-wizard-start-serve":
            self._start_shared_brain()

    def _start_shared_brain(self) -> None:
        self.log_panel.log_info("Starting shared brain in the background…")
        self._do_start_serve()

    @work(thread=True, group="wizard", exit_on_error=False)
    def _do_start_serve(self) -> dict[str, Any]:
        from brainkm.services.serve_helper import start_serve_background

        try:
            status = start_serve_background(self._project_dir, dev=True)
            return {
                "step": "start_serve",
                "running": status.running,
                "detail": status.detail,
                "url": status.health_url,
            }
        except Exception as exc:
            return {"step": "start_serve", "error": str(exc)}

    def _skip_current_step(self) -> None:
        step = STEPS[self._current_step]
        if step == STEP_CLIENT:
            self._apply_client()
            return
        if step == STEP_INSTALL and self._install_outcome == "pending":
            self._install_outcome = "skipped"
        if step == STEP_SEMANTIC:
            self.log_panel.log_info("Skipped semantic quality — hashing remains default")
            try:
                status = self.query_one("#wizard-semantic-status", Static)
                status.update("[dim]● Skipped — FTS + PPR only (T0)[/]")
            except Exception:
                pass
        elif step == STEP_CURSOR_CLI:
            self.log_panel.log_info(
                "Skipped Cursor agent CLI — heuristic distill remains available"
            )
            try:
                status = self.query_one("#wizard-cursor-cli-status", Static)
                status.update("[dim]● Skipped — heuristic Cursor distill still works[/]")
            except Exception:
                pass
        elif step == STEP_CLAUDE_CLI:
            self.log_panel.log_info(
                "Skipped Claude Code CLI — install later with: "
                "npm install -g @anthropic-ai/claude-code"
            )
            try:
                status = self.query_one("#wizard-claude-cli-status", Static)
                status.update("[dim]● Skipped — install later, then run `brainkm doctor`[/]")
            except Exception:
                pass
        elif step == STEP_VIZ_LLM:
            self.log_panel.log_info(
                "Skipped WebLLM prefetch — load a model later in the viz Ask panel"
            )
            try:
                status = self.query_one("#wizard-viz-llm-status", Static)
                status.update("[dim]● Skipped — download on first Ask instead[/]")
            except Exception:
                pass
        self._advance()

    def _advance(self) -> None:
        self._move_step(1)

    def _go_back(self) -> None:
        self._move_step(-1)

    def _move_step(self, amount: int) -> None:
        eligible = self._eligible_steps()
        current = STEPS[self._current_step]
        if current in STAGES:
            eligible = list(STAGES)
        elif current == STEP_DOCTOR and amount < 0:
            eligible = [STEP_DONE, STEP_DOCTOR]
        index = eligible.index(current) + amount
        if 0 <= index < len(eligible):
            self._current_step = STEPS.index(eligible[index])
            self._update_step_visibility()

    def _run_current_step(self) -> None:
        step = STEPS[self._current_step]
        if step == STEP_DONE and self._install_outcome not in {"installed", "verified"}:
            self._current_step = STEPS.index(STEP_INSTALL)
            self._update_step_visibility()
            return
        runners = {
            STEP_PROJECT: self._advance,
            STEP_CLIENT: self._apply_client,
            STEP_INSTALL: self._run_install,
            STEP_DOCTOR: self._run_doctor,
            STEP_SEMANTIC: self._apply_semantic,
            STEP_DISTILL: self._apply_distill_mode,
            STEP_CURSOR_CLI: self._run_cursor_cli,
            STEP_CLAUDE_CLI: self._run_claude_cli,
            STEP_APIKEY: self._apply_api_key,
            STEP_GRAPH: self._run_graph_sync,
            STEP_VIZ_LLM: self._run_viz_llm_prefetch,
        }
        runner = runners.get(step)
        if runner:
            runner()

    # ------------------------------------------------------------------
    # Step implementations
    # ------------------------------------------------------------------

    def _check_project(self) -> None:
        """Step 1: Check if .brain/ exists; note already-wired apps for step 2."""
        brain_dir = self._project_dir / ".brain"
        status = self.query_one("#wizard-project-status", Static)
        if (brain_dir / "config.json").is_file():
            status.update("[bold bright_yellow]● Existing project settings will be updated[/]")
            self.log_panel.log_warning("Existing project settings found.")
        elif brain_dir.is_dir():
            status.update("Existing .brain/ directory · Install will create config.json.")
        else:
            status.update("● .brain/ will be created")
            self.log_panel.log_info(f"Project directory: {self._project_dir}")
        if self._detected_apps:
            apps = ", ".join(self._detected_apps)
            self.log_panel.log_info(
                f"Found existing app wiring: {apps} — pre-selected on next step"
            )
            try:
                client_status = self.query_one("#wizard-client-status", Static)
                mode = "shared brain" if self._shared_mode else "simple (one app)"
                client_status.update(f"[dim]Pre-selected from disk: {apps} — {mode}[/]")
            except Exception:
                pass

    def _apply_client(self) -> None:
        """Step 2: Which coding apps — checkboxes; shared mode if 2+."""
        selected: list[str] = []
        for kind, widget_id, _label in APP_CHECKBOXES:
            try:
                box = self.query_one(f"#{widget_id}", AppPickCheckbox)
                if box.value:
                    selected.append(kind)
            except Exception:
                continue
        if not selected:
            status = self.query_one("#wizard-client-status", Static)
            status.update("Select at least one coding app.")
            return

        if selected != self._selected_apps:
            self._install_outcome = "pending"
            self.query_one("#wizard-done-serve-status", Static).update("")
        self._selected_apps = selected
        self._client = selected[0]
        self._shared_mode = len(selected) > 1

        try:
            status = self.query_one("#wizard-client-status", Static)
            apps = ", ".join(selected)
            mode = "shared brain" if self._shared_mode else "simple (one app)"
            status.update(f"[bold bright_green]● Apps: {apps}[/] — {mode}")
            self.query_one("#wizard-install-status", Static).update("")
            desc = self.query_one("#wizard-install-description", Static)
            desc.update(format_install_description(selected, shared=self._shared_mode))
        except Exception:
            pass
        self.log_panel.log_info(f"Apps={selected} shared_mode={self._shared_mode}")
        self._advance()

    def _run_install(self) -> None:
        mode = "shared HTTP" if self._shared_mode else "simple"
        self.log_panel.log_info(f"Setting up brain ({mode}) for {', '.join(self._selected_apps)}…")
        for name in ("back", "run", "skip"):
            self.query_one(f"#btn-wizard-{name}", Button).disabled = True
        self.query_one("#wizard-install-status", Static).update(
            "Installing and checking app wiring…"
        )
        self._do_install()

    @work(thread=True, group="wizard", exit_on_error=False)
    def _do_install(self) -> dict[str, Any]:
        from brainkm.services.config_loader import load_brain_config, save_brain_config
        from brainkm.services.connect import run_connect
        from brainkm.services.install import run_install
        from brainkm.services.mcp_doctor import inspect_client_status

        apps = list(self._selected_apps)
        primary = apps[0]
        shared = len(apps) > 1
        try:
            result = run_install(
                project_dir=self._project_dir,
                dev=True,
                force=False,
                no_graph=True,
                client=primary,
                http=shared,
            )
            # Always enable silent capture for max efficiency.
            cfg = load_brain_config(self._project_dir)
            cfg = cfg.model_copy(
                update={
                    "capture": cfg.capture.model_copy(update={"auto_observe": True}),
                }
            )
            if shared:
                cfg = cfg.model_copy(
                    update={
                        "mcp": cfg.mcp.model_copy(update={"transport": "http"}),
                    }
                )
            save_brain_config(self._project_dir, cfg)

            connect_notes: list[str] = []
            transport = "http" if shared else "stdio"
            for app in apps[1:]:
                cr = run_connect(
                    app,
                    self._project_dir,
                    transport=transport,
                    hooks=True,
                    dev=True,
                    update_config=True,
                )
                connect_notes.extend(str(p) for p in cr.files_written)
                connect_notes.extend(cr.warnings)
            # Re-wire primary for http URL when shared (install already wrote it).
            if shared:
                run_connect(
                    primary,
                    self._project_dir,
                    transport="http",
                    hooks=True,
                    dev=True,
                    update_config=True,
                )
        except Exception as exc:
            return {
                "step": STEP_INSTALL,
                "error": str(exc),
                "client": primary,
                "shared": shared,
            }
        verified = brain_db_path(self._project_dir).is_file() and all(
            status.transport == transport
            and status.hooks_present
            and (not shared or status.has_bearer)
            for status in (inspect_client_status(self._project_dir, app) for app in apps)
        )
        return {
            "step": STEP_INSTALL,
            "client": primary,
            "apps": apps,
            "shared": shared,
            "verified": verified,
            "project_dir": str(result.project_dir),
            "files_written": [str(p) for p in result.files_written] + connect_notes,
            "files_skipped": [str(p) for p in result.files_skipped],
            "warnings": list(result.warnings),
        }

    def _run_doctor(self) -> None:
        self.log_panel.log_info("Running hardware doctor…")
        self._do_doctor()

    @work(thread=True, group="wizard", exit_on_error=False)
    def _do_doctor(self) -> dict[str, Any]:
        try:
            from brainkm.services.ollama_advisor import build_doctor_report, format_doctor_report

            report = build_doctor_report(project_dir=self._project_dir)
            return {
                "step": STEP_DOCTOR,
                "formatted": format_doctor_report(report),
                "recommended": report.recommendation.model,
                "reachable": report.ollama.reachable,
            }
        except Exception as exc:
            return {"step": STEP_DOCTOR, "error": str(exc)}

    def _apply_semantic(self) -> None:
        """Step 5: consent for MiniLM (+ optional CE). Skip leaves defaults."""
        try:
            radio = self.query_one("#wizard-semantic-radio", RadioSet)
            self._semantic_enable = radio.pressed_index == 0
        except Exception:
            self._semantic_enable = False
        try:
            check = self.query_one("#wizard-rerank-check", Checkbox)
            self._semantic_rerank = bool(check.value) and self._semantic_enable
        except Exception:
            self._semantic_rerank = False

        if not self._semantic_enable:
            self.log_panel.log_info("Semantic quality skipped — hashing embeddings remain default")
            try:
                status = self.query_one("#wizard-semantic-status", Static)
                status.update("[dim]● Skipped — FTS + PPR only (T0)[/]")
            except Exception:
                pass
            self._advance()
            return

        self.log_panel.log_info(
            f"Enabling MiniLM (rerank={self._semantic_rerank}) — may download ~90 MB…"
        )
        self._do_semantic_enable()

    @work(thread=True, group="wizard", exit_on_error=False)
    def _do_semantic_enable(self) -> dict[str, Any]:
        import json

        from brainkm.adapters.onnx_models import ensure_semantic_models
        from brainkm.services.config_loader import config_path, load_brain_config
        from brainkm.services.rerank import reset_cross_encoder_cache
        from brainkm.services.semantic import semantic_ready

        ready = semantic_ready(self._project_dir)
        missing_deps = not (
            ready.get("onnxruntime") and ready.get("tokenizers") and ready.get("huggingface_hub")
        )
        if missing_deps:
            return {
                "step": STEP_SEMANTIC,
                "error": (
                    f"Missing [semantic] deps. Install with: {ready.get('deps_install_hint')} "
                    "then re-run this step or enable in Config editor."
                ),
                "deps_hint": ready.get("deps_install_hint"),
            }

        flags = ensure_semantic_models(
            include_cross_encoder=self._semantic_rerank,
            on_ready=reset_cross_encoder_cache,
        )
        if not flags.get("biencoder"):
            return {
                "step": STEP_SEMANTIC,
                "error": "MiniLM download/cache failed — left hashing; try again later.",
            }
        if self._semantic_rerank and not flags.get("cross_encoder"):
            # Still enable semantic; warn about CE
            ce_warn = "Cross-encoder cache failed — rerank will use cosine fallback."
        else:
            ce_warn = None

        cfg = load_brain_config(self._project_dir)
        data = cfg.model_dump(mode="json")
        data.setdefault("semantic", {})
        data["semantic"]["enabled"] = True
        data.setdefault("recall", {})
        data["recall"]["rerank"] = bool(self._semantic_rerank)
        path = config_path(self._project_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return {
            "step": STEP_SEMANTIC,
            "enabled": True,
            "rerank": self._semantic_rerank,
            "warning": ce_warn,
        }

    def _annotate_distill_radios(self) -> None:
        """Probe backends and annotate distill radio labels with readiness."""
        self._do_annotate_distill_radios()

    @work(thread=True, group="wizard-annotate", exclusive=True, exit_on_error=False)
    def _do_annotate_distill_radios(self) -> dict[str, Any]:
        from brainkm.services.distill_status import (
            build_distill_status,
            format_distill_status_line,
        )

        try:
            statuses = build_distill_status(project_dir=self._project_dir)
            return {
                "step": "annotate-distill",
                "by_mode": {s.mode: {"ready": s.ready, "detail": s.detail} for s in statuses},
                "line": format_distill_status_line(statuses),
            }
        except Exception as exc:
            return {"step": "annotate-distill", "error": str(exc)}

    def _apply_distill_mode(self) -> None:
        """Read distill radio selection and write to config."""
        mode_map = {i: mode for i, mode in enumerate(PRIMARY_DISTILL_MODES)}
        try:
            radio_set = self.query_one("#wizard-distill-radio", RadioSet)
            idx = radio_set.pressed_index
            self._distill_mode = mode_map.get(idx, "rules")
        except Exception:
            self._distill_mode = "rules"

        self.log_panel.log_info(f"Selected distill mode: {self._distill_mode}")
        consent = self.query_one("#wizard-groq-consent", Checkbox).value
        self._do_apply_distill(consent)

    def _run_cursor_cli(self) -> None:
        """Optional Agent CLI upgrade — only for Cursor client + cursor distill."""
        cursor_relevant = self._client == "cursor" and self._distill_mode == "cursor"
        try:
            desc = self.query_one("#wizard-cursor-cli-description", Static)
            if cursor_relevant:
                desc.update(
                    "Not a separate distill mode. Only upgrades cursor mode: "
                    "heuristic Cursor distill already works without this. "
                    "Install the agent CLI for optional LLM-quality extraction."
                )
            else:
                desc.update(
                    "Skipped — Agent CLI only applies when agent client is Cursor "
                    f"and distill_mode is cursor "
                    f"(client={self._client}, distill={self._distill_mode})."
                )
        except Exception:
            pass
        if not cursor_relevant:
            self.log_panel.log_info(
                "Skipping Agent CLI — requires client=cursor and distill_mode=cursor"
            )
            self._advance()
            return
        self.log_panel.log_info("Checking Cursor agent CLI…")
        self._do_cursor_cli()

    @work(thread=True, group="wizard", exit_on_error=False)
    def _do_cursor_cli(self) -> dict[str, Any]:
        from brainkm.services.cursor_advisor import (
            build_cursor_doctor_report,
            ensure_cursor_agent_path,
            format_cursor_report,
            install_cursor_agent_cli,
            probe_cursor_agent,
        )

        try:
            ensure_cursor_agent_path()
            status = probe_cursor_agent()
            installed = False
            install_error: str | None = None
            if not status.found:
                install_result = install_cursor_agent_cli()
                installed = True
                install_error = install_result.error
                status = probe_cursor_agent()
            report = build_cursor_doctor_report(project_dir=self._project_dir)
            return {
                "step": STEP_CURSOR_CLI,
                "found": status.found,
                "bin_path": status.bin_path,
                "installed": installed,
                "install_error": install_error,
                "formatted": format_cursor_report(report),
            }
        except Exception as exc:
            return {"step": STEP_CURSOR_CLI, "error": str(exc)}

    def _run_claude_cli(self) -> None:
        """Optional Claude Code CLI install — only relevant when claude is selected."""
        claude_relevant = "claude" in self._selected_apps
        try:
            desc = self.query_one("#wizard-claude-cli-description", Static)
            if claude_relevant:
                desc.update(
                    "Installs the `claude` CLI so Claude Code can run `/mcp` and pick up "
                    ".mcp.json / hooks written in Step 3."
                )
            else:
                desc.update(
                    f"Skipped — Claude Code CLI only applies when Claude Code is a selected "
                    f"app (selected apps: {', '.join(self._selected_apps) or self._client})."
                )
        except Exception:
            pass
        if not claude_relevant:
            self.log_panel.log_info(
                "Skipping Claude Code CLI — Claude Code is not among the selected apps"
            )
            self._advance()
            return
        self.log_panel.log_info("Checking Claude Code CLI…")
        self._do_claude_cli()

    @work(thread=True, group="wizard", exit_on_error=False)
    def _do_claude_cli(self) -> dict[str, Any]:
        from brainkm.services.claude_advisor import (
            format_claude_cli_report,
            install_claude_cli,
            probe_claude_cli,
        )

        try:
            status = probe_claude_cli()
            installed = False
            install_error: str | None = None
            if not status.found:
                install_result = install_claude_cli()
                installed = True
                install_error = install_result.error
                status = probe_claude_cli()
            return {
                "step": STEP_CLAUDE_CLI,
                "found": status.found,
                "bin_path": status.bin_path,
                "installed": installed,
                "install_error": install_error,
                "formatted": format_claude_cli_report(status),
            }
        except Exception as exc:
            return {"step": STEP_CLAUDE_CLI, "error": str(exc)}

    @work(thread=True, group="wizard", exit_on_error=False)
    def _do_apply_distill(self, consent: bool) -> dict[str, Any]:
        import json

        from brainkm.services.config_loader import config_path

        cp = config_path(self._project_dir)
        if cp.is_file():
            cfg = json.loads(cp.read_text(encoding="utf-8"))
        else:
            cfg = {}
        capture = cfg.setdefault("capture", {})
        capture["distill_mode"] = self._distill_mode
        if self._distill_mode == "groq":
            capture["cloud_distill_acknowledged"] = consent
        cp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        return {"step": STEP_DISTILL, "mode": self._distill_mode}

    def _apply_api_key(self) -> None:
        """API key step: Write GROQ_API_KEY to .env."""
        try:
            key_input = self.query_one("#wizard-groq-key", Input)
        except Exception:
            self._advance()
            return
        api_key = key_input.value.strip()
        if not api_key:
            self.log_panel.log_info("No API key provided — skipping")
            self._advance()
            return
        self.log_panel.log_info("Writing GROQ_API_KEY to .env…")
        self._do_apply_api_key(api_key)

    @work(thread=True, group="wizard", exit_on_error=False)
    def _do_apply_api_key(self, api_key: str) -> dict[str, Any]:
        from brainkm.services.install import resolve_project_dir

        root = resolve_project_dir(self._project_dir)
        env_path = root / ".env"
        lines: list[str] = []
        found = False
        if env_path.is_file():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                if line.startswith("GROQ_API_KEY="):
                    lines.append(f"GROQ_API_KEY={api_key}")
                    found = True
                else:
                    lines.append(line)
        if not found:
            lines.append(f"GROQ_API_KEY={api_key}")
        env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        try:
            env_path.chmod(0o600)
        except OSError:
            pass

        # Verify
        try:
            from brainkm.services.groq_advisor import build_groq_report

            report = build_groq_report(project_dir=root)
            return {
                "step": STEP_APIKEY,
                "reachable": report.status.reachable,
                "masked": report.api_key_masked,
            }
        except Exception as exc:
            return {"step": STEP_APIKEY, "error": str(exc)}

    def _run_graph_sync(self) -> None:
        self.log_panel.log_info("Starting graph sync…")
        self._do_graph_sync()

    @work(thread=True, group="wizard", exit_on_error=False)
    def _do_graph_sync(self) -> dict[str, Any]:
        try:
            from brainkm.services.config_loader import load_brain_config
            from brainkm.services.graphify_sync import sync_graph

            cfg = load_brain_config(self._project_dir)
            result = sync_graph(
                project_dir=self._project_dir,
                config=cfg,
                extract=True,
            )
            return {
                "step": STEP_GRAPH,
                "status": result.status,
                "message": result.message,
                "node_count": result.import_result.node_count if result.import_result else 0,
            }
        except Exception as exc:
            return {"step": STEP_GRAPH, "error": str(exc)}

    def _selected_viz_model_id(self) -> str:
        from brainkm.services.webllm_prefetch import DEFAULT_MODEL_ID

        mapping = {
            0: "Llama-3.2-1B-Instruct-q4f16_1-MLC",
            1: "Llama-3.2-3B-Instruct-q4f16_1-MLC",
            2: "SmolLM2-360M-Instruct-q4f16_1-MLC",
        }
        try:
            radio = self.query_one("#wizard-viz-llm-radio", RadioSet)
            return mapping.get(radio.pressed_index, DEFAULT_MODEL_ID)
        except Exception:
            return DEFAULT_MODEL_ID

    def _run_viz_llm_prefetch(self) -> None:
        model_id = self._selected_viz_model_id()
        self.log_panel.log_info(f"Prefetching WebLLM model: {model_id}")
        self.log_panel.log_plain("  (large download — progress appears below)")
        self._do_viz_llm_prefetch(model_id)

    def _log_prefetch_progress(self, line: str) -> None:
        """UI-thread callback for live WebLLM download progress."""
        self.log_panel.log_plain(line)

    @work(thread=True, group="wizard", exit_on_error=False)
    def _do_viz_llm_prefetch(self, model_id: str) -> dict[str, Any]:
        import json

        from brainkm.services.config_loader import config_path
        from brainkm.services.webllm_prefetch import prefetch_webllm_model

        def progress(name: str, done: int, total: int) -> None:
            if name == "done":
                line = f"  finished {total} files"
            elif done == 0 or done % 5 == 0 or done + 1 == total:
                line = f"  [{done}/{total}] {name}"
            else:
                return
            try:
                self.app.call_from_thread(self._log_prefetch_progress, line)
            except Exception:
                pass

        result = prefetch_webllm_model(model_id, progress=progress)

        # Persist preference into .brain/config.json
        cp = config_path(self._project_dir)
        if cp.is_file():
            cfg = json.loads(cp.read_text(encoding="utf-8"))
        else:
            cfg = {}
        cfg.setdefault("viz", {})["webllm_model"] = model_id
        cfg["viz"]["webllm_prefetch"] = True
        cp.parent.mkdir(parents=True, exist_ok=True)
        cp.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")

        out: dict[str, Any] = {
            "step": STEP_VIZ_LLM,
            "model_id": model_id,
            "cache_dir": str(result.cache_dir),
            "files_downloaded": result.files_downloaded,
            "files_skipped": result.files_skipped,
            "bytes_downloaded": result.bytes_downloaded,
            "already_cached": result.already_cached,
        }
        if result.error:
            out["error"] = result.error
        return out

    # ------------------------------------------------------------------
    # Worker result handler
    # ------------------------------------------------------------------

    def _on_worker_state_changed(self, event: Worker.StateChanged) -> None:
        if event.state == WorkerState.ERROR:
            group = event.worker.group or ""
            if group in {"wizard", "wizard-semantic"}:
                self.log_panel.log_error(f"Step failed: {event.worker.error}")
                if group == "wizard" and STEPS[self._current_step] == STEP_INSTALL:
                    self._handle_wizard_result(
                        {"step": STEP_INSTALL, "error": str(event.worker.error)}
                    )
            return
        if event.state != WorkerState.SUCCESS:
            return
        if event.worker.group == "wizard-annotate":
            self._handle_annotate_result(event.worker.result)
            return
        if event.worker.group == "wizard-semantic":
            self._apply_semantic_step(event.worker.result)
            return
        if event.worker.group == "wizard":
            self._handle_wizard_result(event.worker.result)

    def _handle_annotate_result(self, result: dict[str, Any]) -> None:
        if result.get("error"):
            try:
                status = self.query_one("#wizard-distill-status", Static)
                status.update(
                    f"[dim]Readiness probe failed: {escape_markup(str(result['error']))}[/]"
                )
            except Exception:
                pass
            return

        base_labels = {mode: DISTILL_MODE_LABELS[mode] for mode in PRIMARY_DISTILL_MODES}
        by_mode = result.get("by_mode") or {}
        for mode, base in base_labels.items():
            try:
                button = self.query_one(f"#radio-distill-{mode}", RadioButton)
            except Exception:
                continue
            info = by_mode.get(mode) or {}
            detail = str(info.get("detail", ""))
            ready = bool(info.get("ready", False))
            if mode == "cursor":
                suffix = f" — {detail}" if detail else ""
            elif ready:
                suffix = " — ready"
            else:
                suffix = f" — {detail}" if detail else " — unreachable"
            button.label = f"{base}{suffix}"

        try:
            status = self.query_one("#wizard-distill-status", Static)
            status.update(f"[dim]{escape_markup(result.get('line', ''))}[/]")
        except Exception:
            pass

    def _handle_wizard_result(self, result: dict[str, Any]) -> None:
        step = result.get("step", "")

        if step == STEP_INSTALL:
            if result.get("error"):
                self._update_step_visibility()
                self._install_outcome = "failed"
                self._update_summary()
                self.log_panel.log_error(f"Install failed: {result['error']}")
                status = self.query_one("#wizard-install-status", Static)
                status.update(f"[bold bright_red]✗ {escape_markup(str(result['error']))}[/]")
                return
            self._install_outcome = "verified" if result.get("verified") else "installed"
            self._shared_mode = bool(result.get("shared", self._shared_mode))
            if result.get("apps"):
                self._selected_apps = list(result["apps"])
                self._client = self._selected_apps[0]
            for path in result.get("files_written", []):
                self.log_panel.log_plain(f"  wrote {path}")
            for path in result.get("files_skipped", []):
                self.log_panel.log_plain(f"  kept  {path}")
            for warning in result.get("warnings", []):
                self.log_panel.log_warning(warning)
            status = self.query_one("#wizard-install-status", Static)
            apps = ", ".join(result.get("apps") or [result.get("client", self._client)])
            mode = "shared" if self._shared_mode else "simple"
            status.update(f"Installation {self._install_outcome} ({mode}: {apps})")
            installed_apps = list(result.get("apps") or [result.get("client") or self._client])
            if "claude" in installed_apps:
                self.log_panel.log_info(
                    "Claude: hooks in .claude/settings.json — leave Auto Memory alone; "
                    "brainkm holds team decisions + graph. Run `brainkm doctor` to verify."
                )
            if "codex" in installed_apps:
                self.log_panel.log_info(
                    "Codex: trust `.codex/`, then `/hooks` for brainkm commands — "
                    "untrusted project hooks are skipped."
                )
            if "antigravity" in installed_apps and self._shared_mode:
                self.log_panel.log_info(
                    "Antigravity: HTTP MCP field is serverUrl in .agents/mcp_config.json."
                )
            self._advance()

        elif step == "start_serve":
            status = self.query_one("#wizard-done-serve-status", Static)
            if result.get("error"):
                self.log_panel.log_error(str(result["error"]))
                status.update(f"[bold bright_red]✗ {escape_markup(str(result['error']))}[/]")
                return
            if result.get("running"):
                self.log_panel.log_success("Shared brain is running")
                status.update(
                    "[bold bright_green]✓ Brain running[/] "
                    f"({escape_markup(str(result.get('url', '')))})"
                )
            else:
                self.log_panel.log_warning(f"Brain not reachable yet: {result.get('detail', '')}")
                status.update(
                    "[bold bright_yellow]● Started but not healthy yet — wait a few seconds "
                    "or check Dashboard[/]"
                )
            return

        elif step == STEP_DOCTOR:
            if result.get("error"):
                self.log_panel.log_error(f"Doctor failed: {result['error']}")
                status = self.query_one("#wizard-doctor-status", Static)
                status.update(f"[bold bright_red]✗ {escape_markup(str(result['error']))}[/]")
            else:
                for line in result.get("formatted", "").strip().splitlines():
                    self.log_panel.log_plain(line)
                status = self.query_one("#wizard-doctor-status", Static)
                recommended = escape_markup(str(result.get("recommended", "?")))
                reachable = result.get("reachable", False)
                state = "[bold bright_green]●[/]" if reachable else "[bold bright_red]●[/]"
                status.update(
                    f"{state} Ollama {'reachable' if reachable else 'unreachable'} "
                    f"| Recommended: [bold]{recommended}[/]"
                )
            self._advance()

        elif step == STEP_SEMANTIC:
            status = self.query_one("#wizard-semantic-status", Static)
            if result.get("error"):
                self.log_panel.log_error(str(result["error"]))
                status.update(f"[bold bright_yellow]● {escape_markup(str(result['error']))}[/]")
                # Advance anyway — T0 remains usable.
                self._advance()
                return
            if result.get("warning"):
                self.log_panel.log_warning(str(result["warning"]))
            self.log_panel.log_success(f"Semantic enabled (rerank={result.get('rerank', False)})")
            status.update(
                f"[bold bright_green]✓ MiniLM enabled[/] "
                f"(rerank={'on' if result.get('rerank') else 'off'})"
            )
            self._advance()

        elif step == STEP_DISTILL:
            self.log_panel.log_success(f"Distill mode set to: {result.get('mode', '?')}")
            self._advance()

        elif step == STEP_CURSOR_CLI:
            if result.get("error"):
                self.log_panel.log_warning(f"Cursor agent CLI step: {result['error']}")
                status = self.query_one("#wizard-cursor-cli-status", Static)
                status.update(
                    f"[bold bright_yellow]● {escape_markup(str(result['error']))}[/] "
                    "— heuristic distill still works"
                )
            else:
                if result.get("installed"):
                    self.log_panel.log_info("Ran official Cursor agent install script")
                for line in result.get("formatted", "").strip().splitlines():
                    self.log_panel.log_plain(line)
                status = self.query_one("#wizard-cursor-cli-status", Static)
                if result.get("found"):
                    path = escape_markup(str(result.get("bin_path", "?")))
                    status.update(f"[bold bright_green]✓ Agent CLI ready[/] ({path})")
                else:
                    err = result.get("install_error") or "not found after install"
                    status.update(
                        f"[bold bright_yellow]● Agent CLI unavailable[/] "
                        f"({escape_markup(str(err))}) — heuristic distill still works"
                    )
            self._advance()

        elif step == STEP_CLAUDE_CLI:
            if result.get("error"):
                self.log_panel.log_warning(f"Claude Code CLI step: {result['error']}")
                status = self.query_one("#wizard-claude-cli-status", Static)
                status.update(f"[bold bright_yellow]● {escape_markup(str(result['error']))}[/]")
            else:
                if result.get("installed"):
                    self.log_panel.log_info("Ran: npm install -g @anthropic-ai/claude-code")
                for line in result.get("formatted", "").strip().splitlines():
                    self.log_panel.log_plain(line)
                status = self.query_one("#wizard-claude-cli-status", Static)
                if result.get("found"):
                    path = escape_markup(str(result.get("bin_path", "?")))
                    status.update(f"[bold bright_green]✓ Claude Code CLI ready[/] ({path})")
                else:
                    err = result.get("install_error") or "not found after install"
                    status.update(
                        f"[bold bright_yellow]● Claude Code CLI unavailable[/] "
                        f"({escape_markup(str(err))}) — install manually, then run "
                        "`brainkm doctor`"
                    )
            self._advance()

        elif step == STEP_APIKEY:
            if result.get("error"):
                self.log_panel.log_error(f"API key verification failed: {result['error']}")
                status = self.query_one("#wizard-apikey-status", Static)
                status.update(f"[bold bright_red]✗ {escape_markup(str(result['error']))}[/]")
            else:
                reachable = result.get("reachable", False)
                status = self.query_one("#wizard-apikey-status", Static)
                if reachable:
                    masked = escape_markup(str(result.get("masked", "?")))
                    status.update(f"[bold bright_green]✓ Groq reachable[/] (key: {masked})")
                    self.log_panel.log_success("Groq API key verified and reachable")
                else:
                    status.update("[bold bright_yellow]● Key saved but Groq unreachable[/]")
                    self.log_panel.log_warning("Groq API key saved but endpoint unreachable")
            self._advance()

        elif step == STEP_GRAPH:
            if result.get("error"):
                self.log_panel.log_warning(f"Graph sync skipped: {result['error']}")
                status = self.query_one("#wizard-graph-status", Static)
                status.update(
                    f"[bold bright_yellow]● Skipped: {escape_markup(str(result['error']))}[/]"
                )
            else:
                node_count = result.get("node_count", 0)
                self.log_panel.log_success(f"Graph synced: {node_count} code nodes")
                status = self.query_one("#wizard-graph-status", Static)
                status.update(f"[bold bright_green]✓ {node_count} code nodes imported[/]")
            self._advance()

        elif step == STEP_VIZ_LLM:
            status = self.query_one("#wizard-viz-llm-status", Static)
            model_id = escape_markup(str(result.get("model_id", "?")))
            if result.get("error"):
                self.log_panel.log_warning(f"WebLLM prefetch: {result['error']}")
                status.update(
                    f"[bold bright_yellow]● Prefetch failed[/] ({model_id}) — "
                    "Ask can still download in-browser later"
                )
            elif result.get("already_cached"):
                self.log_panel.log_success(f"Already cached: {result.get('cache_dir')}")
                status.update(f"[bold bright_green]✓ Already cached[/] {model_id}")
            else:
                mb = int(result.get("bytes_downloaded", 0)) / (1024 * 1024)
                self.log_panel.log_success(
                    f"Downloaded {result.get('files_downloaded', 0)} files "
                    f"({mb:.0f} MB) → {result.get('cache_dir')}"
                )
                status.update(
                    f"[bold bright_green]✓ Prefetched[/] {model_id} "
                    f"({result.get('files_downloaded', 0)} files)"
                )
            self._advance()

    # ------------------------------------------------------------------
    # Screen switching
    # ------------------------------------------------------------------

    def action_switch_dashboard(self) -> None:
        self.app.switch_screen("dashboard")

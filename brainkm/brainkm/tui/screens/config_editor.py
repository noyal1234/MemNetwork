"""Config Editor screen — form-based editing of .brain/config.json."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, Static
from textual.worker import Worker, WorkerState

from brainkm.tui.theme import bracket_label, escape_markup
from brainkm.tui.widgets.config_form import SECTION_FIELDS, ConfigForm

TASKS = {
    "Capture": ("capture", "injection", "handover"),
    "Retrieval": ("recall", "semantic", "budget"),
    "Integrations": ("groq", "ollama", "git", "graphify"),
    "Advanced": ("decay",),
}


class ConfigEditorScreen(Screen):
    """Phase 2 — form-based config editing with Pydantic validation."""

    BINDINGS = [
        ("ctrl+s", "save", "Save"),
        *[Binding(f"f{i}", f"task('{task}')", task, show=False) for i, task in enumerate(TASKS, 1)],
        ("d", "switch_dashboard", "Dashboard"),
        ("a", "switch_actions", "Actions"),
        ("w", "switch_wizard", "Wizard"),
        ("escape", "switch_dashboard", "Back"),
    ]

    def __init__(self, project_dir: Path | None = None) -> None:
        super().__init__()
        self._project_dir = project_dir
        self._section = "capture"
        self._save_message = ""
        self._config_dict: dict[str, Any] = {}
        self._raw_config: dict[str, Any] = {}
        self._dirty = False
        self._validation_error: str | None = None
        self._api_key_dirty = False
        self._baseline_loaded = False
        self._baseline: dict[str, Any] = {}
        self._baseline_bytes: bytes | None = None
        self._parse_errors: dict[str, dict[str, str]] = {}
        self._invalid_field: str | None = None
        self.is_saving = False
        self.is_reloading = False

    @property
    def is_dirty(self) -> bool:
        """True when config forms or the Groq key field have unsaved edits."""
        return bool(self._dirty or self._api_key_dirty)

    def discard(self, after: Callable[[], None] | None = None) -> None:
        """Clear the draft and wait for the saved values to mount."""
        if self.is_reloading or self.is_saving:
            return
        self.query_one("#field-groq-api-key", Input).value = ""
        self._reload_config(after)

    def compose(self) -> ComposeResult:
        yield Header()
        # Layout column (not dock): scroll (1fr) + Save row above Footer.
        # dock:bottom on #config-buttons fights Footer and clips Save on short terminals.
        with Vertical(id="config-layout"):
            with Horizontal(id="config-tasks"):
                for number, task in enumerate(TASKS, 1):
                    yield Button(f"F{number} {task}", id=f"task-{task}")
            with Horizontal(id="config-sections"):
                for section in SECTION_FIELDS:
                    yield Button(section.title(), id=f"pick-{section}")
                yield Button("API key", id="jump-key")
            with Horizontal(id="config-workspace"):
                with VerticalScroll(id="config-container"):
                    with Vertical(id="config-load-problem", classes="config-section"):
                        yield Static(
                            "", id="config-load-error", markup=False, classes="validation-error"
                        )
                        yield Button(bracket_label("Retry"), id="btn-retry-config")
                    # Placeholder — forms are mounted dynamically on_mount
                    yield Vertical(id="config-forms")

                    # --- API Key section (separate — writes to .env) ---
                    with Vertical(id="key-section", classes="config-section"):
                        yield Static(
                            "Groq API key",
                            classes="section-title",
                        )
                        yield Static(
                            "Stored in project .env file, never in config.json or brain.db",
                            classes="key-help",
                        )
                        yield Static(
                            "Loading…",
                            id="groq-api-key-status",
                            classes="api-key-status",
                        )
                        with Horizontal(classes="config-field-row"):
                            yield Label("New key:", classes="field-label")
                            yield Input(
                                placeholder="gsk_… (leave blank to keep current)",
                                password=True,
                                id="field-groq-api-key",
                            )

                with VerticalScroll(id="config-changes"):
                    yield Static("PENDING CHANGES", classes="section-title")
                    yield Static("", id="changed-fields", markup=False)
            yield Static("", id="validation-status", markup=False)
            with Horizontal(id="config-buttons"):
                yield Button(
                    "Save",
                    id="btn-save",
                    classes="-primary",
                    disabled=True,
                )
                yield Button("Discard", id="btn-discard")
                yield Button("Dashboard", id="btn-back")
                error = Button("Fix invalid field", id="btn-config-error", classes="-error")
                error.display = False
                yield error
                yield Button("Changes", id="show-changes")
        yield Footer()

    def on_resize(self, event: events.Resize) -> None:
        self.set_class(event.size.width < 70, "narrow-toolbar")
        self.set_class(event.size.width < 105, "compact-config")
        if self.focused and self.query_one("#config-container") in self.focused.ancestors:
            self.call_after_refresh(self.focused.scroll_visible, animate=False)

    def action_task(self, task: str) -> None:
        self._select_section(TASKS[task][0])
        self.query_one(f"#pick-{self._section}").focus()

    def _select_section(self, section: str) -> None:
        self._close_changes()
        self._section = section
        self.query_one("#jump-key").display = section == "groq" and self._baseline_loaded
        for task, sections in TASKS.items():
            active = section in sections
            self.query_one(f"#task-{task}").set_class(active, "current")
            for name in sections:
                button = self.query_one(f"#pick-{name}")
                button.display = active
                button.set_class(name == section, "current")
        for form in self.query(ConfigForm):
            form.display = form.id == f"form-{section}"
        for line in self.query("#distill-status-line"):
            line.display = section == "capture"
        self.query_one("#key-section").display = section == "groq" and self._baseline_loaded
        self.query_one("#config-container", VerticalScroll).scroll_home(animate=False)

    def _close_changes(self) -> None:
        self.remove_class("showing-changes")
        self.query_one("#show-changes", Button).label = "Changes"

    def action_save(self) -> None:
        if not self.query_one("#btn-save", Button).disabled:
            self._save_config()

    def on_mount(self) -> None:
        """Load config and render forms."""
        self.query_one("#config-load-problem").display = False
        self._select_section(self._section)
        self._reload_config()

    def _reload_config(self, after: Callable[[], None] | None = None) -> None:
        self._close_changes()
        self.query_one("#jump-key").display = False
        self._save_message = ""
        self.is_reloading = True
        self._baseline_loaded = False
        self._update_save_button()
        self.query_one("#field-groq-api-key", Input).disabled = True
        self._render_config(after)

    @work(group="config-load")
    async def _render_config(self, after: Callable[[], None] | None) -> None:
        try:
            result = await asyncio.to_thread(self._load_config)
            await self._apply_loaded_config(result)
        finally:
            self.is_reloading = False
            self._update_save_button()
            self.query_one("#field-groq-api-key", Input).disabled = False
        if after is not None:
            after()

    @staticmethod
    def _read_config_bytes(path: Path) -> bytes | None:
        try:
            return path.read_bytes()
        except FileNotFoundError:
            if path.is_symlink():
                raise
            return None

    def _load_config(self) -> dict[str, Any]:
        from brainkm.models.brain_config import BrainConfig
        from brainkm.services.config_loader import config_path, validate_project_roots_exist

        path = config_path(self._project_dir)
        try:
            original = self._read_config_bytes(path)
            if original is None:
                raw = None
                parsed = BrainConfig().model_dump()
            else:
                raw = json.loads(original.decode("utf-8"))
                config = BrainConfig.model_validate(raw)
                validate_project_roots_exist(config, self._project_dir)
                parsed = config.model_dump()
                # Projects that predate this setting keep the hook off.
                if "commit_trace" not in (raw.get("git") or {}):
                    parsed["git"]["commit_trace"] = False
        except ValidationError as exc:
            reasons = [
                f"{'.'.join(map(str, error['loc']))} — {error['msg']}"
                for error in exc.errors(include_input=False, include_url=False)
            ]
            return {"path": path, "error": "\n".join(reasons)}
        except (ValueError, OSError) as exc:
            return {"path": path, "error": str(exc)}
        return {"parsed": parsed, "raw": raw if raw is not None else parsed, "bytes": original}

    def _on_worker_state_changed(self, event: Worker.StateChanged) -> None:
        if event.state == WorkerState.ERROR:
            err = escape_markup(str(event.worker.error or "unknown"))
            group = event.worker.group or ""
            if group == "config-save":
                self._save_message = "Save failed"
                self._set_saving(False)
                self.notify(f"Save failed: {err}", severity="error")
            elif group == "api-key-status":
                try:
                    status = self.query_one("#groq-api-key-status", Static)
                    status.update(f"Current key: unknown ({err})")
                    status.set_classes("api-key-status value--muted")
                except Exception:
                    pass
            return
        if event.state != WorkerState.SUCCESS:
            return
        worker = event.worker
        if worker.group == "distill-status":
            self._apply_distill_status(worker.result)
        elif worker.group == "api-key-status":
            self._apply_api_key_status(worker.result)
        elif worker.group == "config-save":
            self._apply_save_result(worker.result)

    def _apply_distill_status(self, result: dict[str, Any]) -> None:
        try:
            line = self.query_one("#distill-status-line", Static)
        except Exception:
            return
        capture = self._config_dict.get("capture", {})
        if capture.get("distill_mode") == "groq" and not capture.get("cloud_distill_acknowledged"):
            line.update("Groq is disabled while consent is off. Distillation uses local rules.")
            return
        if result.get("error"):
            line.update(escape_markup(f"Distill readiness: unknown ({result['error']})"))
            return
        line.update(escape_markup(result.get("line", "Distill readiness: unknown")))

    def _apply_api_key_status(self, result: dict[str, Any]) -> None:
        status = self.query_one("#groq-api-key-status", Static)
        if result.get("error"):
            status.update(escape_markup(f"Current key: unknown ({result['error']})"))
            status.set_classes("api-key-status value--muted")
            return
        if result.get("present") and result.get("masked"):
            status.update(f"Current key: {result['masked']}")
            status.set_classes("api-key-status value--ok")
        else:
            status.update("Current key: not set")
            status.set_classes("api-key-status value--warning")

    def _apply_save_result(self, result: dict[str, Any]) -> None:
        if result.get("config_saved"):
            self._raw_config = result["raw"]
            self._baseline_bytes = result["bytes"]
            self._baseline = dict(self._config_dict)
            self._dirty = False

        self._save_message = "Settings saved"
        if result.get("error"):
            self._save_message = (
                "Settings saved · Key not saved" if result.get("config_saved") else "Save failed"
            )
            self.notify(escape_markup(str(result["error"])), severity="error")
        for warn in result.get("commit_trace_warnings") or []:
            self.notify(escape_markup(str(warn)), severity="warning")
        if result.get("commit_trace_hook_error"):
            self.notify(
                escape_markup(f"Commit-trace hook: {result['commit_trace_hook_error']}"),
                severity="warning",
            )
        if result.get("api_key_saved"):
            self._api_key_dirty = False
            try:
                self.query_one("#field-groq-api-key", Input).value = ""
            except Exception:
                pass
            self._save_message = "Settings saved · Groq key written to .env"
            self._update_api_key_status()
        self._set_saving(False)

    async def _apply_loaded_config(self, result: dict) -> None:
        forms_container = self.query_one("#config-forms", Vertical)
        self._parse_errors.clear()
        self._show_validation({})
        await forms_container.remove_children()
        problem = self.query_one("#config-load-problem")
        problem.display = "error" in result
        self.query_one("#key-section").display = False
        self.query_one("#config-container", VerticalScroll).scroll_home(animate=False)
        if "error" in result:
            self._dirty = False
            self._api_key_dirty = False
            self.query_one("#config-load-error", Static).update(
                f"Cannot load {result['path']}\n{result['error']}"
            )
            self._update_save_button()
            return

        self._baseline_bytes = result["bytes"]
        self._baseline = result["parsed"]
        self._config_dict = dict(self._baseline)
        self._raw_config = result["raw"]
        forms: list[Any] = []
        for section_name in SECTION_FIELDS:
            section_data = self._config_dict.get(section_name, {})
            if isinstance(section_data, dict):
                forms.append(
                    ConfigForm(
                        section_name,
                        section_data,
                        id=f"form-{section_name}",
                    )
                )
            if section_name == "capture":
                forms.append(
                    Static(
                        "Distill readiness: loading…",
                        id="distill-status-line",
                        classes="field-help",
                    )
                )

        if forms:
            await forms_container.mount(*forms)

        self._dirty = False
        self._api_key_dirty = False
        self._validation_error = None
        self._baseline_loaded = True
        self._select_section(self._section)
        self._update_save_button()
        self._update_api_key_status()
        self._load_distill_status()

    def _update_api_key_status(self) -> None:
        """Kick off a threaded Groq key probe (never blocks the UI)."""
        try:
            status = self.query_one("#groq-api-key-status", Static)
            status.update("Current key: Checking…")
            status.set_classes("api-key-status value--muted")
        except Exception:
            pass
        self._do_api_key_status()

    @work(thread=True, group="api-key-status", exclusive=True, exit_on_error=False)
    def _do_api_key_status(self) -> dict[str, Any]:
        from brainkm.services.groq_advisor import build_groq_report

        try:
            report = build_groq_report(project_dir=self._project_dir)
            return {
                "present": report.api_key_present,
                "masked": report.api_key_masked or "",
            }
        except Exception as exc:
            return {"error": str(exc)}

    def on_config_form_changed(self, event: ConfigForm.Changed) -> None:
        """A config field was edited — update our dict and validate."""
        if not self._baseline_loaded:
            return
        self._save_message = ""
        self._config_dict[event.section] = event.data
        self._parse_errors[event.section] = event.errors
        self._dirty = self._config_dict != self._baseline or any(self._parse_errors.values())
        self._validate_config()
        if event.section == "capture":
            self._apply_distill_status({"line": "Distill readiness: checking…"})
            self._load_distill_status()

    def _load_distill_status(self) -> None:
        """Refresh the capture-section distill readiness line."""
        self._do_load_distill_status()

    @work(thread=True, group="distill-status", exclusive=True, exit_on_error=False)
    def _do_load_distill_status(self) -> dict[str, Any]:
        from brainkm.services.distill_status import (
            build_distill_status,
            format_distill_status_line,
        )

        try:
            statuses = build_distill_status(project_dir=self._project_dir)
            return {"line": f"Distill readiness: {format_distill_status_line(statuses)}"}
        except Exception as exc:
            return {"error": str(exc)}

    def on_input_changed(self, event: Input.Changed) -> None:
        """Track edits to the Groq API key input, which lives outside any
        ConfigForm and therefore isn't covered by on_config_form_changed.
        Without this, entering *only* an API key (no other config edit)
        would leave Save permanently disabled.
        """
        if event.input.id == "field-groq-api-key":
            if event.value.strip():
                self._save_message = ""
            self._api_key_dirty = bool(event.value.strip())
            self._update_save_button()

    def _validate_config(self) -> None:
        """Run Pydantic validation on the merged config."""
        from brainkm.models.brain_config import BrainConfig

        errors: dict[str, str] = {}
        try:
            BrainConfig.model_validate(self._merged_config())
        except ValidationError as exc:
            for error in exc.errors(include_input=False, include_url=False):
                section, *parts = map(str, error["loc"])
                errors[f"field-{section}-{'__'.join(parts)}"] = error["msg"]

        for section, invalid in self._parse_errors.items():
            for key, message in invalid.items():
                errors[f"field-{section}-{key.replace('.', '__')}"] = message
        self._show_validation(errors)
        self._update_save_button()

    def _merged_config(self) -> dict[str, Any]:
        return {
            **self._raw_config,
            **{section: self._config_dict[section] for section in SECTION_FIELDS},
        }

    def _show_validation(self, errors: dict[str, str]) -> None:
        self._invalid_field = None
        for field_error in self.query(".field-error").results(Static):
            field_id = field_error.id.removeprefix("error-")
            message = errors.get(field_id)
            field_error.display = message is not None
            if message is not None:
                field_error.update(message)
                if self._invalid_field is None:
                    self._invalid_field = field_id
        self._validation_error = next(iter(errors.values()), None)
        summary = self.query_one("#btn-config-error", Button)
        summary.display = self._invalid_field is not None
        status = self.query_one("#validation-status", Static)
        status.set_classes("validation-error" if errors else "")

    def _changed_fields(self) -> list[str]:
        changes = []
        for section, fields in SECTION_FIELDS.items():
            before = self._baseline.get(section, {})
            after = self._config_dict.get(section, {})
            for field in fields:
                key = field["key"]
                old, new = before, after
                for part in key.split("."):
                    old = old.get(part) if isinstance(old, dict) else None
                    new = new.get(part) if isinstance(new, dict) else None
                if old != new or key in self._parse_errors.get(section, {}):
                    changes.append(f"{section.title()} · {field['label']}")
        if self._api_key_dirty:
            changes.append("Groq · API key")
        return changes

    def _update_save_button(self) -> None:
        changes = self._changed_fields()
        self.query_one("#changed-fields", Static).update("\n\n".join(changes) or "No changes")
        message = self._save_message or "No unsaved changes"
        if changes and not self._save_message:
            message = f"{len(changes)} changed  /  {changes[0]}"
            if len(changes) > 1:
                message += f"  +{len(changes) - 1} more"
        if not self._baseline_loaded:
            message = "Loading settings…" if self.is_reloading else "Settings unavailable"
        elif self.is_saving:
            message = "Saving…"
        elif self._validation_error:
            message = self._validation_error
        self.query_one("#validation-status", Static).update(message)
        self.query_one("#btn-save", Button).disabled = (
            self.is_saving
            or not self._baseline_loaded
            or not self.is_dirty
            or self._validation_error is not None
        )

    def _set_saving(self, saving: bool) -> None:
        self.is_saving = saving
        for selector in ("#btn-discard", "#field-groq-api-key", "#config-forms"):
            self.query_one(selector).disabled = saving
        self._update_save_button()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        key = event.button.id or ""
        if key == "show-changes":
            if self.has_class("showing-changes"):
                self._close_changes()
            else:
                self.add_class("showing-changes")
                event.button.label = "Edit"
        elif key == "jump-key":
            self._close_changes()
            self.query_one("#field-groq-api-key").focus()
            self.call_after_refresh(self.query_one("#key-section").scroll_visible, animate=False)
        elif key.startswith("task-"):
            self.action_task(key.removeprefix("task-"))
        elif key.startswith("pick-"):
            self._select_section(key.removeprefix("pick-"))
        elif event.button.id == "btn-save":
            self._save_config()
        elif event.button.id in {"btn-discard", "btn-retry-config"}:
            self.discard()
        elif event.button.id == "btn-config-error" and self._invalid_field:
            self._select_section(self._invalid_field.split("-", 2)[1])
            field = self.query_one(f"#{self._invalid_field}")
            field.focus()
            self.call_after_refresh(field.parent.parent.scroll_visible, animate=False)
        elif event.button.id == "btn-back":
            self.action_switch_dashboard()

    def _save_config(self) -> None:
        """Validate on the UI thread, then write config/.env in a worker."""
        from brainkm.models.brain_config import BrainConfig

        if self.query_one("#btn-save", Button).disabled:
            return

        try:
            validated = BrainConfig.model_validate(self._merged_config())
        except ValidationError as exc:
            self.notify(escape_markup(f"Cannot save: {exc}"), severity="error")
            return

        output = validated.model_dump(mode="json")
        try:
            api_key = self.query_one("#field-groq-api-key", Input).value.strip()
        except Exception:
            api_key = ""

        self._set_saving(True)

        self._do_save(output, api_key, self._baseline_bytes)

    @work(thread=True, group="config-save", exclusive=True, exit_on_error=False)
    def _do_save(
        self, output: dict[str, Any], api_key: str, original: bytes | None
    ) -> dict[str, Any]:
        from brainkm.services.config_loader import config_path

        result: dict[str, Any] = {"config_saved": False, "api_key_saved": False}
        cfg_path = config_path(self._project_dir)
        data = (json.dumps(output, indent=2) + "\n").encode("utf-8")
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=cfg_path.parent, suffix=".json.tmp", delete=False
            ) as f:
                tmp_path = Path(f.name)
                f.write(data)
            if self._read_config_bytes(cfg_path) != original:
                return {"error": "Settings changed on disk. Use Discard to reload before saving."}
            os.replace(tmp_path, cfg_path)
            result.update(config_saved=True, raw=output, bytes=data)
        except OSError as exc:
            return {"error": str(exc)}
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

        from brainkm.services.install import resolve_hook_command, resolve_project_dir

        root = resolve_project_dir(self._project_dir)

        if api_key:
            try:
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
                result["api_key_saved"] = True
            except Exception as exc:
                return {
                    **result,
                    "error": f"Config saved but .env write failed: {exc}",
                }

        # Keep post-commit hook in sync with explicit git.commit_trace.
        try:
            from brainkm.models.brain_config import BrainConfig
            from brainkm.services.config_loader import should_install_commit_hook
            from brainkm.services.git_note import (
                install_post_commit_hook,
                uninstall_post_commit_hook,
            )

            validated = BrainConfig.model_validate(output)
            if should_install_commit_hook(root, validated):
                hook_result = install_post_commit_hook(
                    root,
                    brainkm_bin=resolve_hook_command(dev=True),
                )
                result["commit_trace_hook"] = str(hook_result.path) if hook_result.path else None
                result["commit_trace_warnings"] = list(hook_result.warnings)
            else:
                result["commit_trace_hook_removed"] = uninstall_post_commit_hook(root)
        except Exception as exc:
            result["commit_trace_hook_error"] = str(exc)

        return result

    # ------------------------------------------------------------------
    # Screen switching
    # ------------------------------------------------------------------

    def action_switch_dashboard(self) -> None:
        self.app.switch_screen("dashboard")

    def action_switch_actions(self) -> None:
        self.app.switch_screen("actions")

    def action_switch_wizard(self) -> None:
        self.app.switch_screen("wizard")

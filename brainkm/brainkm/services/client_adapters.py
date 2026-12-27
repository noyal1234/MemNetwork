"""Client adapter abstraction for hooks / transcripts / install snippets."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:
    from brainkm.services.hooks import HookRunResult

ClientKind = Literal["cursor", "claude", "codex", "antigravity", "generic"]


@dataclass(frozen=True)
class HookCommand:
    event: str
    command: str
    matcher: str | None = None


class ClientAdapter(Protocol):
    kind: ClientKind
    fail_soft: bool

    def normalize_stdin(self, payload: str, event: str | None) -> str: ...

    def hook_output(self, result: HookRunResult, event: str) -> dict | None: ...

    def failure_output(self, hook: str, event: str | None) -> dict | None: ...

    def hook_events(self) -> list[str]: ...

    def transcript_style(self) -> str: ...

    def agents_snippet(self) -> str: ...

    def config_dir_name(self) -> str: ...


AGENTS_SNIPPET = """# brainkm — project memory routing

Memory accumulates from **hooks** (SessionStart injection, SessionEnd distill,
PostToolUse observations). You do **not** need to call `remember` for ordinary learning.

Use the **brainkm** MCP tools:

| Question | Tool |
|----------|------|
| Why did we choose X? | `recall` |
| What calls / imports X? Impact of changing Y? | `traverse` |
| Bounded multi-file task context | `context_pack` (include a symbol or path) |
| What changed in this file recently, and why? | `trace_changes` (path) — use instead of `git log`/Bash, even mid process/ops debugging |
| Pin durable truth or correct a wrong auto-capture | `remember` |
| A returned node_id from recall/context_pack/traverse was right or wrong | `feedback` (signal=used/wrong) |
| Force a save now (no native PreCompact on this host) | `checkpoint` |

Packs are hints — always verify in source before editing.
Prefer `traverse` for blast-radius; `context_pack` before opening 3+ files.
Expand truncated ids via `recall` with `truncation_followup: true`.
"""


class _HookAdapter:
    fail_soft = True

    def normalize_stdin(self, payload: str, event: str | None) -> str:
        return payload

    def failure_output(self, hook: str, event: str | None) -> dict | None:
        return None

    def hook_output(self, result: HookRunResult, event: str) -> dict | None:
        from brainkm.services.hooks import build_cursor_hook_stdout

        try:
            return build_cursor_hook_stdout(result, event)
        except ValueError:
            # Capture-only events have no Cursor envelope.
            return None


def _skipped(hook: str) -> HookRunResult:
    from brainkm.services.hooks import HookRunResult

    return HookRunResult(hook=hook, session_id=None, skipped=True, reason="hook failed")


class CursorClientAdapter(_HookAdapter):
    kind: ClientKind = "cursor"

    def hook_events(self) -> list[str]:
        return [
            "sessionStart",
            "sessionEnd",
            "preCompact",
            "preToolUse",
            "postToolUse",
            "beforeSubmitPrompt",
        ]

    def transcript_style(self) -> str:
        return "cursor_jsonl"

    def agents_snippet(self) -> str:
        return AGENTS_SNIPPET

    def config_dir_name(self) -> str:
        return ".cursor"


class ClaudeClientAdapter(_HookAdapter):
    def hook_output(self, result: HookRunResult, event: str) -> dict | None:
        from brainkm.services.hooks import build_claude_hook_stdout

        return build_claude_hook_stdout(result, event)

    kind: ClientKind = "claude"

    def hook_events(self) -> list[str]:
        return [
            "sessionStart",
            "sessionEnd",
            "preCompact",
            "postCompact",
            "preToolUse",
            "postToolUse",
            "userPromptSubmit",
            "postToolUseFailure",
            "subagentStart",
            "subagentStop",
            "stop",
        ]

    def transcript_style(self) -> str:
        return "claude_jsonl"

    def agents_snippet(self) -> str:
        return (
            AGENTS_SNIPPET
            + "\nInstalled for Claude Code via `brainkm install --client claude`.\n"
            + "Frozen SessionStart context does not replace live `recall` / `traverse` / "
            + "`context_pack` / `trace_changes` — call those tools when the question matches "
            + "(load via ToolSearch first if deferred). Pass `session_id` (echoed in the "
            + "SessionStart banner and UserPromptSubmit reminder) on every call so usage "
            + "attributes correctly instead of pooling into `__anon__`.\n"
            + "\n## Coexistence with Claude native memory\n\n"
            + "| What | Where | Why |\n"
            + "|------|-------|-----|\n"
            + "| Personal prefs / debug insights | Claude Auto Memory | Per-user |\n"
            + "| Project architecture decisions | brainkm (`recall`) | Shared + survives compaction |\n"
            + "| Team coding conventions | `CLAUDE.md` / `.claude/rules` | Static policy |\n"
            + "| Wrong auto-captures | brainkm `remember` `action=correct` | Supersedes edge |\n"
            + "\n"
            + "- **CLAUDE.md / `.claude/rules`** = authored project instructions (static).\n"
            + "- **Claude Auto Memory (`MEMORY.md`)** = Claude's private notes — leave alone.\n"
            + "- **brainkm** = searchable project brain (decisions, graph, compaction survival).\n"
        )

    def config_dir_name(self) -> str:
        return ".claude"


class CodexClientAdapter(_HookAdapter):
    def hook_output(self, result: HookRunResult, event: str) -> dict | None:
        from brainkm.services.hooks import build_codex_hook_stdout

        return build_codex_hook_stdout(result, event)

    def failure_output(self, hook: str, event: str | None) -> dict | None:
        return self.hook_output(_skipped(hook), event or "stop")

    kind: ClientKind = "codex"

    def hook_events(self) -> list[str]:
        return [
            "sessionStart",
            "userPromptSubmit",
            "preToolUse",
            "postToolUse",
            "preCompact",
            "postCompact",
            "stop",  # Codex has no SessionEnd — Stop runs session-end capture
        ]

    def transcript_style(self) -> str:
        return "codex_jsonl"

    def agents_snippet(self) -> str:
        return (
            AGENTS_SNIPPET
            + "\nInstalled for OpenAI Codex CLI via `brainkm install --client codex`.\n"
            + "\n## Coexistence with Codex\n\n"
            + "- **AGENTS.md** = authored project instructions (static).\n"
            + "- **brainkm** = searchable project brain (decisions, graph, compaction survival).\n"
            + "- MCP lives in `.codex/config.toml` under `[mcp_servers.brainkm]` "
            "(not a JSON mcp.json).\n"
            + "- Trust this project's `.codex/` layer, then open `/hooks` in Codex and "
            "trust the brainkm hooks — Codex skips untrusted project hooks.\n"
            + "- Shared with Cursor / Claude / Antigravity: one `brainkm serve` + "
            "`connect --http`.\n"
        )

    def config_dir_name(self) -> str:
        return ".codex"


class AntigravityClientAdapter(_HookAdapter):
    def hook_output(self, result: HookRunResult, event: str) -> dict | None:
        from brainkm.services.hooks import build_antigravity_hook_stdout

        return build_antigravity_hook_stdout(result, event)

    def failure_output(self, hook: str, event: str | None) -> dict | None:
        return self.hook_output(_skipped(hook), event) if event else None

    def normalize_stdin(self, payload: str, event: str | None) -> str:
        from brainkm.services.hooks import normalize_antigravity_stdin

        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            return payload
        if not isinstance(data, dict):
            return payload
        return json.dumps(normalize_antigravity_stdin(data, event=event))

    kind: ClientKind = "antigravity"

    def hook_events(self) -> list[str]:
        return [
            "preInvocation",
            "preToolUse",
            "postToolUse",
            "stop",
            "sessionStart",  # optional bonus if host accepts
        ]

    def transcript_style(self) -> str:
        return "antigravity_jsonl"

    def agents_snippet(self) -> str:
        return (
            AGENTS_SNIPPET
            + "\nInstalled for Antigravity via `brainkm install --client antigravity`.\n"
            + "\n## Coexistence with Antigravity native config\n\n"
            + "- **`.agents/rules` / `AGENTS.md`** = authored static instructions.\n"
            + "- **brainkm** = searchable project brain (decisions, graph, session survival).\n"
            + "- Grant `mcp(brainkm/*)` so recall/context_pack are not stuck in Ask mode.\n"
            + "- Do not stack Mem0 (or similar) with brainkm on the same project.\n"
        )

    def config_dir_name(self) -> str:
        return ".agents"


class GenericClientAdapter(_HookAdapter):
    fail_soft = False

    kind: ClientKind = "generic"

    def hook_events(self) -> list[str]:
        return []

    def transcript_style(self) -> str:
        return "generic_jsonl"

    def agents_snippet(self) -> str:
        return (
            AGENTS_SNIPPET
            + "\nNo IDE hooks installed. Use `brainkm capture` / `brainkm handover` manually.\n"
            + "Shared HTTP example: see `.brain/mcp.http.example.json` after "
            "`brainkm connect generic --http`.\n"
        )

    def config_dir_name(self) -> str:
        return ".brain"


def get_client_adapter(kind: ClientKind | str) -> ClientAdapter:
    mapping: dict[str, ClientAdapter] = {
        "cursor": CursorClientAdapter(),
        "claude": ClaudeClientAdapter(),
        "codex": CodexClientAdapter(),
        "antigravity": AntigravityClientAdapter(),
        "generic": GenericClientAdapter(),
    }
    adapter = mapping.get(str(kind).strip().lower())
    if adapter is None:
        msg = f"unknown client: {kind}"
        raise ValueError(msg)
    return adapter

"""Replay local hook traffic without model calls. Run from a checkout with brainkm installed."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from brainkm.bench.bench_db import ensure_fixture_neuron
from brainkm.bench.endtask_bench import load_endtask_fixture
from brainkm.db.connection import connect
from brainkm.db.migrate import migrate
from brainkm.models.brain_config import BrainConfig
from brainkm.services import context_pack
from brainkm.services.hooks import run_pre_tool_use, run_user_prompt_submit
from brainkm.services.memory import token_count


def events():
    for name in ("endtask_v1", "endtask_memory_v1"):
        fixture = load_endtask_fixture(name)
        for task in fixture["tasks"]:
            if task["id"] in fixture["core_task_ids"]:
                yield name, {"prompt": task["prompt"]}
    for prompt in (
        "Where is BudgetConfig defined?",
        "Run the unit tests",
        "Fix a typo in README.md",
        "Show the current value of total_tokens",
        "List the files under src/",
        "Format hooks.py and run lint",
    ):
        yield "routine", {"prompt": prompt}
    path = "brainkm/brainkm/services/hooks.py"
    for tool, inputs in [
        ("Read", {"file_path": path}),
        ("Grep", {"pattern": "HookRunResult"}),
        ("Glob", {"pattern": "**/hooks.py"}),
    ]:
        yield "search", {"tool_name": tool, "tool_input": inputs}
    for command in ("rg HookRunResult", "cat", "head -30", "git diff --", "wc -l", "grep import"):
        yield "shell", {"tool_name": "Bash", "tool_input": {"command": f"{command} {path}"}}
    for tool in ("Write", "Edit"):
        yield "edit", {"tool_name": tool, "tool_input": {"file_path": path}}


def replay(root: Path, client: str) -> dict[str, Counter]:
    migrate(project_dir=root, run_integrity_check=False)
    conn = connect(root / ".brain" / "brain.db")
    try:
        ensure_fixture_neuron(
            conn,
            node_id="hooks-fact",
            title="hooks.py PreToolUse",
            content="Shell packs seed from source paths in commands",
        )
        conn.commit()
    finally:
        conn.close()

    totals: dict[str, Counter] = {}
    # Count calls while executing the real retrieval and rendering implementation.
    with patch.object(
        context_pack, "compile_context_pack", wraps=context_pack.compile_context_pack
    ) as spy:
        for index, (group, data) in enumerate(events()):
            counts = totals.setdefault(group, Counter())
            handler = run_user_prompt_submit if "prompt" in data else run_pre_tool_use
            before = spy.call_count
            result = handler(
                json.dumps(dict(data, session_id=f"replay-{index:02}")),
                project_dir=root,
                config=BrainConfig(),
                client=client,
            )
            text = result.additional_context or ""
            counts.update(
                events=1,
                lookups=spy.call_count - before,
                injections=int(bool(text)),
                tokens=token_count(text) if text else 0,
            )
    return totals


if __name__ == "__main__":
    for host in ("claude", "codex", "cursor", "antigravity"):
        with TemporaryDirectory() as directory:
            print(host, json.dumps(replay(Path(directory), host)))

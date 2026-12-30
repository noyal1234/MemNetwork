"""Decide when unsolicited hook context is worth offering. Explicit MCP calls bypass this."""

from __future__ import annotations

import re

_MEMORY_INTENT = re.compile(
    r"\b(?:recall|remember|context_pack|trace_changes|traverse|"
    r"decisions?|rationale|trade[- ]?offs?|alternatives?|rejected|superseded|"
    r"conventions?|mandated|required by|standardized|policy|architecture|architectural|"
    r"previous(?:ly)?|earlier|last session|handover|happened before|regression|"
    r"recurring|stopped working|"
    r"why (?:did|do|does|was|were|is|are)|what (?:changed|broke|was)|"
    r"history|blast radius|callers?|dependents?|(?:what|who) (?:calls|imports|uses)|"
    r"what breaks|call graph|impact (?:of|on)|multi[- ]file|across (?:files|modules|packages)|"
    r"acceptance criteria|(?:gate|threshold) (?:for|must|required)|project memory|"
    r"(?:use|ask|check|consult) brainkm)\b",
    re.IGNORECASE,
)


def needs_memory_hint(text: str) -> bool:
    """Reserve proactive nudges for evidence of history, project rules or impact."""
    return bool(_MEMORY_INTENT.search(text))


def is_source_lookup(command: str) -> bool:
    """Only bypass simple reads. Preserve history, compound commands and edits."""
    if "|" in command:
        # All stages must independently qualify. Reject shell control flow.
        return all(is_source_lookup(stage) for stage in command.split("|"))
    if any(char in command for char in ";&<>\n`$"):
        return False
    words = command.split()
    if not words:
        return False
    program = words[0].rsplit("/", 1)[-1]
    if program == "git":
        return len(words) > 1 and words[1] in {"status", "diff", "grep", "ls-files"}
    if program == "sed":
        return len(words) > 1 and words[1] == "-n" and " -i" not in command
    return program in {"rg", "grep", "cat", "head", "tail", "ls", "wc", "nl", "less"}


def suggested_tool(text: str) -> str:
    """Choose a single starting point for an already eligible hint."""
    if re.search(
        r"\b(?:trace_changes|what changed|what broke|file history|git history)\b", text, re.I
    ):
        return "trace_changes"
    if re.search(
        r"\b(?:traverse|callers?|dependents?|blast radius|call graph|impact|"
        r"(?:what|who) (?:calls|imports|uses))\b",
        text,
        re.I,
    ):
        return "traverse"
    if re.search(
        r"\b(?:context_pack|multi[- ]file|across (?:files|modules|packages))\b", text, re.I
    ):
        return "context_pack"
    return "recall"

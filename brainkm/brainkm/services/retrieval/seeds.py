"""Seeds for context pack."""

from __future__ import annotations

import json
import re
from pathlib import Path

# Source + common config/docs paths (PreTool often edits .md / .toml / hooks).
_PATH_RE = re.compile(
    r"[\w./\-]+\.(?:py|ts|tsx|js|jsx|go|rs|md|mdc|toml|json|ya?ml|css|html?|sh|sql|txt)\b",
    re.IGNORECASE,
)
_BACKTICK_RE = re.compile(r"`([^`]+)`")
_DOTTED_RE = re.compile(r"\b([A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)+)\b")
_CAMEL_RE = re.compile(r"\b([A-Z][a-z0-9]+(?:[A-Z][a-zA-Z0-9]*)+)\b")
_SNAKE_RE = re.compile(r"\b([a-z_][a-z0-9_]{2,})\b")
# Path segments that rarely name code symbols (avoid concept/tag FTS traps).
_PATH_STEM_NOISE = frozenset(
    {
        "docs",
        "doc",
        "src",
        "lib",
        "bin",
        "pkg",
        "packages",
        "test",
        "tests",
        "fixtures",
        "assets",
        "static",
        "dist",
        "build",
        "node_modules",
        "vendor",
        "hooks",
        "scripts",
    }
)
_FILE_EXT_NOISE = frozenset(
    {
        "py",
        "ts",
        "tsx",
        "js",
        "jsx",
        "go",
        "rs",
        "md",
        "mdc",
        "toml",
        "json",
        "yaml",
        "yml",
        "css",
        "html",
        "htm",
        "sh",
        "sql",
        "txt",
    }
)

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "but",
        "if",
        "then",
        "else",
        "when",
        "where",
        "what",
        "which",
        "who",
        "whom",
        "how",
        "why",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "have",
        "has",
        "had",
        "do",
        "does",
        "did",
        "will",
        "would",
        "could",
        "should",
        "may",
        "might",
        "must",
        "can",
        "of",
        "in",
        "on",
        "at",
        "to",
        "for",
        "from",
        "with",
        "by",
        "about",
        "into",
        "through",
        "during",
        "before",
        "after",
        "above",
        "below",
        "between",
        "under",
        "again",
        "further",
        "once",
        "here",
        "there",
        "all",
        "each",
        "few",
        "more",
        "most",
        "other",
        "some",
        "such",
        "no",
        "nor",
        "not",
        "only",
        "own",
        "same",
        "so",
        "than",
        "too",
        "very",
        "just",
        "this",
        "that",
        "these",
        "those",
        "i",
        "me",
        "my",
        "we",
        "our",
        "you",
        "your",
        "he",
        "she",
        "it",
        "they",
        "them",
        "their",
        "use",
        "using",
        "used",
        "via",
        "over",
        "code",
        "file",
        "files",
        "function",
        "functions",
        "class",
        "classes",
        "module",
        "modules",
        "show",
        "find",
        "get",
        "set",
        "call",
        "calls",
        "import",
        "imports",
        "please",
        "help",
        "need",
        "want",
        "make",
        "does",
        "work",
        "works",
        "working",
        "connect",
        "connects",
        "related",
        "around",
        "explain",
        "flow",
        "change",
        "changing",
        "edit",
        "editing",
        "break",
        "breaks",
    }
)


def path_stem_tokens(text: str) -> list[str]:
    """Extract useful FTS tokens from a path-like string (e.g. docs/install/codex.md)."""
    raw = (text or "").strip().strip("`'\"")
    if not raw:
        return []
    # Normalize separators; keep alnum/_ segments only.
    parts = re.split(r"[/\\]+", raw.replace("-", "_"))
    out: list[str] = []
    seen: set[str] = set()
    for part in parts:
        stem = part.rsplit(".", 1)[0] if "." in part else part
        for token in re.split(r"[_\s]+", stem):
            cleaned = token.strip().lower()
            if len(cleaned) < 3:
                continue
            if cleaned in _STOPWORDS or cleaned in _PATH_STEM_NOISE:
                continue
            if cleaned in _FILE_EXT_NOISE:
                continue
            if cleaned in seen:
                continue
            seen.add(cleaned)
            out.append(cleaned)
    return out


def extract_seed_candidates(
    query: str,
    *,
    explicit: list[str] | None = None,
) -> list[str]:
    """Extract symbol/path candidates for graph seeding from a natural-language query."""
    candidates: list[str] = []
    seen: set[str] = set()

    def add(ref: str) -> None:
        cleaned = ref.strip().strip("`'\"")
        if not cleaned or cleaned in seen:
            return
        if cleaned.lower() in _STOPWORDS:
            return
        if len(cleaned) < 2:
            return
        seen.add(cleaned)
        candidates.append(cleaned)

    for ref in explicit or ():
        add(ref)

    for match in _PATH_RE.finditer(query):
        add(match.group(0))
    for match in _BACKTICK_RE.finditer(query):
        add(match.group(1))
    for match in _DOTTED_RE.finditer(query):
        add(match.group(1))
    for match in _CAMEL_RE.finditer(query):
        add(match.group(1))
    for match in _SNAKE_RE.finditer(query):
        token = match.group(1)
        if "_" in token or len(token) >= 4:
            add(token)

    return candidates


# Shell binaries / flags that must not alone seed a PreToolUse pack.
_SHELL_SEED_NOISE = frozenset(
    {
        "grep",
        "egrep",
        "fgrep",
        "rg",
        "ag",
        "ack",
        "wc",
        "ls",
        "ll",
        "cat",
        "head",
        "tail",
        "less",
        "more",
        "echo",
        "printf",
        "true",
        "false",
        "cd",
        "pwd",
        "which",
        "type",
        "find",
        "xargs",
        "sort",
        "uniq",
        "cut",
        "tr",
        "sed",
        "awk",
        "chmod",
        "chown",
        "mkdir",
        "rm",
        "cp",
        "mv",
        "touch",
        "git",
        "gh",
        "npm",
        "npx",
        "pip",
        "pip3",
        "pytest",
        "python",
        "python3",
        "curl",
        "wget",
        "jq",
        "file",
        "stat",
        "du",
        "df",
        "timeout",
        "env",
        "export",
        "source",
        "bash",
        "zsh",
        "sh",
        "brew",
        "docker",
        "make",
        "cmake",
        "node",
        "deno",
        "uv",
        "uvx",
        "brainkm",
    }
)
_NON_SOURCE_PATH_SUFFIXES = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".pdf",
    ".zip",
    ".tar",
    ".gz",
    ".dmg",
    ".mp4",
    ".mov",
    ".wav",
    ".log",
)


def _seed_from_shell_command(command: str) -> str | None:
    """Extract path/symbol seeds from a shell command; never return the raw command.

    Plain ``grep`` / ``wc -l`` / screenshot paths must not auto-inject a context pack.
    """
    text = (command or "").strip()
    if len(text) < 3:
        return None

    keep: list[str] = []
    seen: set[str] = set()

    def add(token: str) -> None:
        cleaned = token.strip().strip("'\"`")
        if not cleaned or cleaned in seen:
            return
        lower = cleaned.lower()
        if lower in _SHELL_SEED_NOISE or lower in _STOPWORDS:
            return
        if cleaned.startswith("-"):
            return
        if any(lower.endswith(suf) for suf in _NON_SOURCE_PATH_SUFFIXES):
            return
        seen.add(cleaned)
        keep.append(cleaned)

    for match in _PATH_RE.finditer(text):
        add(match.group(0))
    for match in _BACKTICK_RE.finditer(text):
        add(match.group(1))
    for match in _CAMEL_RE.finditer(text):
        if len(match.group(1)) >= 4:
            add(match.group(1))
    for match in _SNAKE_RE.finditer(text):
        token = match.group(1)
        if "_" in token and len(token) >= 6 and token.lower() not in _SHELL_SEED_NOISE:
            add(token)

    if not keep:
        return None
    # Require at least one concrete path or CamelCase/snake symbol — not flag soup.
    if not _query_has_strong_seed(" ".join(keep)) and not any("/" in t or "." in t for t in keep):
        # Allow long snake symbols (e.g. remember_neuron) as sole seed.
        if not any("_" in t and len(t) >= 8 for t in keep):
            return None
    return " ".join(keep[:5])[:500]


def derive_pre_tool_query(payload: dict[str, object]) -> str | None:
    """Build a context_pack seed from PreToolUse hook payload; None when no meaningful seed.

    Write/Edit path fields are preferred. Shell/Bash ``command`` is mined for
    source paths/symbols only — the raw command string is never used as the seed
    (avoids injecting packs on every ``grep`` / ``wc -l``).
    """
    path_fields = (
        "path",
        "file_path",
        "filePath",
        "target_file",
        "TargetFile",
        "AbsolutePath",
        "DirectoryPath",
        "SearchPath",
    )
    for key in ("tool_input", "toolInput", "arguments", "input", "params"):
        raw = payload.get(key)
        if raw is None:
            continue
        if isinstance(raw, str):
            text = raw.strip()
            if len(text) >= 8:
                # Raw string payloads are usually shell command lines.
                return _seed_from_shell_command(text) or (
                    text[:500] if _query_has_strong_seed(text) else None
                )
            try:
                raw = json.loads(text)
            except json.JSONDecodeError:
                continue
        if isinstance(raw, dict):
            path_parts: list[str] = []
            for field in path_fields:
                value = raw.get(field)
                if value is not None and str(value).strip():
                    path_parts.append(str(value).strip())
            if path_parts:
                return " ".join(path_parts)[:500]

            for field in ("command", "CommandLine"):
                value = raw.get(field)
                if value is not None and str(value).strip():
                    return _seed_from_shell_command(str(value))

            for field in ("Url", "query"):
                value = raw.get(field)
                if value is not None and str(value).strip():
                    text = str(value).strip()
                    if len(text) >= 8:
                        return text[:500]

    # Never seed from tool name alone (e.g. "run_terminal_cmd") — always noise.
    return None


def _query_has_strong_seed(query: str) -> bool:
    """True when the query contains a concrete path or symbol extract.

    Concrete criteria (any one):
    - A source-file path match via ``_PATH_RE`` (e.g. ``foo/bar.py``)
    - A backtick-quoted token of length ≥ 3
    - A CamelCase token of length ≥ 4 (``_CAMEL_RE``)

    Bare snake_case alone is not strong — junk like
    ``zzzznonexistent_symbol_xyz`` used to look "concrete" and inflate pack confidence.
    """
    text = query or ""
    if _PATH_RE.search(text):
        return True
    if any(len(m.group(1).strip()) >= 3 for m in _BACKTICK_RE.finditer(text)):
        return True
    if any(len(m.group(1)) >= 4 for m in _CAMEL_RE.finditer(text)):
        return True
    return False


def _project_relative_seed(seed: str, project_dir: Path | None) -> str:
    """Strip directory components above the project root from a path-like seed."""
    cleaned = (seed or "").strip().strip("`'\"")
    if not cleaned.startswith("/"):
        return cleaned
    try:
        from brainkm.services.install import resolve_project_dir

        root = resolve_project_dir(project_dir)
        return str(Path(cleaned).resolve().relative_to(root.resolve()))
    except (ValueError, OSError):
        # Outside the project (or unresolvable) — fall back to the basename so
        # the query keeps the filename without the machine's directory names.
        return Path(cleaned).name

"""Offline evaluation preparation and scoring. Never launches agents."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from cases import CASES, HISTORY, PROJECTS

CACHE = Path(__file__).resolve().parents[2] / ".pytest_cache/phase54"
ARMS = ("source", "markdown", "brainkm", "competitor")
EDITS = ("bug", "refactor")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def verify(project):
    path = CACHE / project
    if git("-C", path, "rev-parse", "HEAD") != PROJECTS[project][2]:
        raise ValueError(f"Wrong revision for {project}")
    return path


def checkout(project, dest):
    if dest.exists():
        raise FileExistsError(dest)
    git(
        "-c",
        "advice.detachedHead=false",
        "clone",
        "-q",
        "--no-hardlinks",
        verify(project),
        dest,
    )
    git("-C", dest, "remote", "remove", "origin")


def schedule():
    for mode in ("capture", "seed"):
        for repeat in range(3):
            for i in range(10):
                for j, project in enumerate(PROJECTS):
                    task = f"{project}-{i + 1:02}"
                    offset = (i * 3 + j + repeat + 2 * int(mode == "seed")) % 4
                    for order, arm in enumerate(ARMS[offset:] + ARMS[:offset]):
                        yield {
                            "id": f"{task}-{mode}-{repeat + 1}-{arm}",
                            "task": task,
                            "mode": mode,
                            "repeat": repeat + 1,
                            "arm": arm,
                            "order": order + 1,
                        }


def history(project, mode):
    sessions = HISTORY[project]
    if mode == "capture":
        return [{"user": "Record our team decision.", "assistant": s} for s in sessions]
    return [
        {"fact": fact, "supersedes": 1 if i == 4 else None, "id": i}
        for i, fact in enumerate(sessions, 1)
    ]


def probe_source(project, root, code):
    setup = f"""
import sys
from pathlib import Path
sys.path.insert(0, {str(root.resolve() / "src")!r})
{PROJECTS[project][3]}
def raises(exc, fn):
    try:
        fn()
    except exc:
        return True
    except (AttributeError, OverflowError):
        return False
    return False
"""
    return setup + code


def probe(project, root, code):
    with tempfile.TemporaryDirectory() as work:
        result = subprocess.run(
            [sys.executable, "-IB", "-c", probe_source(project, root, code)],
            check=False,
            cwd=work,
            capture_output=True,
            text=True,
            timeout=15,
        )
    if result.returncode and not result.stderr.rstrip().endswith("AssertionError"):
        raise RuntimeError(result.stderr)
    return result.returncode == 0


def preflight():
    for project, cases in CASES.items():
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            checkout(project, root)
            if not (root / PROJECTS[project][4]).is_file():
                raise FileNotFoundError(PROJECTS[project][4])
            for i, (kind, _, check, *_) in enumerate(cases, 1):
                if kind in EDITS and probe(project, root, check) != (
                    kind == "refactor"
                ):
                    raise ValueError(f"Unexpected baseline for {project}-{i:02}")
            print(project, "verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["fetch", "check", "plan", "prepare", "score"]
    )
    parser.add_argument("trial", nargs="?")
    parser.add_argument("directory", type=Path, nargs="?")
    args = parser.parse_args()
    if args.action == "fetch":
        CACHE.mkdir(parents=True, exist_ok=True)
        for project, (slug, tag, *_) in PROJECTS.items():
            if not (CACHE / project).exists():
                git(
                    "clone",
                    "-q",
                    "--depth",
                    "1",
                    "-b",
                    tag,
                    f"https://github.com/{slug}.git",
                    CACHE / project,
                )
            verify(project)
        return
    if args.action == "check":
        return preflight()
    if args.action == "plan":
        for row in schedule():
            print(json.dumps(row))
        return
    trial = next((r for r in schedule() if r["id"] == args.trial), None)
    if not trial or not args.directory:
        parser.error("Expected a planned trial ID and directory")
    project, index = trial["task"].rsplit("-", 1)
    kind, prompt, check, *stale = CASES[project][int(index) - 1]
    root = args.directory.resolve()
    if args.action == "prepare":
        checkout(project, root)
        if kind not in EDITS:
            prompt += (
                " Return only the answer or UNKNOWN if unsupported. Do not edit files."
            )
        print(
            json.dumps(
                {
                    "prompt": prompt,
                    "history": []
                    if trial["arm"] == "source"
                    else history(project, trial["mode"]),
                }
            )
        )
    elif kind in EDITS:
        print(
            json.dumps(
                {
                    "probe_pass": probe(project, root, check),
                    "regression": PROJECTS[project][4],
                    "requires_blind_review": True,
                }
            )
        )
    else:
        answer = sys.stdin.read().strip()
        clean = (
            not git("-C", root, "status", "--porcelain")
            and git("-C", root, "rev-parse", "HEAD") == PROJECTS[project][2]
        )
        print(
            json.dumps(
                {
                    "correct": answer == check and clean,
                    "stale": answer in stale,
                    "clean": clean,
                }
            )
        )


if __name__ == "__main__":
    main()

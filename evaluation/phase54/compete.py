"""Phase 5.5 competitive trial coordinator. No paid requests without --live."""

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

import agent
import arms
import run

IMAGE = "brainkm-eval:phase55"


def isolated(root, *cmd):
    proc = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--pull=never",
            "--network=none",
            "--read-only",
            "-e",
            "PYTHONPATH=/repo/src",
            "--tmpfs",
            "/tmp:rw,size=64m",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--pids-limit=64",
            "--memory=512m",
            "--cpus=1",
            "-v",
            f"{root}:/repo:ro",
            IMAGE,
            "timeout",
            "45",
            "python",
            "-B",
            *cmd,
        ],
        timeout=65,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"Scorer {proc.returncode}: {proc.stderr[-500:]}")
    return {"pass": proc.returncode == 0, "output": (proc.stdout + proc.stderr)[-4000:]}


def score_edit(project, root, check):
    source = run.probe_source(project, Path("/repo"), check)
    regression = run.PROJECTS[project][4]
    return {
        "probe": isolated(root, "-I", "-c", source),
        "regression": isolated(
            root,
            "-c",
            f"import sys,pytest; sys.path.insert(0,'/repo/src'); sys.exit(pytest.main(['-q','-p','no:cacheprovider','/repo/{regression}']))",
        ),
    }


def preflight():
    with (
        tempfile.TemporaryDirectory() as tmp,
        arms.competitor(
            Path(tmp), [{"fact": "offline smoke test", "id": 1}], []
        ) as search,
    ):
        if not search("offline"):
            raise RuntimeError("Competitor smoke check failed")
    for project, cases in run.CASES.items():
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            run.checkout(project, root)
            ref = next(c for c in cases if c[0] == "refactor")
            checks = score_edit(project, root, ref[2])
            if not all(c["pass"] for c in checks.values()):
                raise RuntimeError(checks)
            print(project, "scorer ready")


def trial(row, config, dest, send=agent.complete):
    project, index = row["task"].rsplit("-", 1)
    kind, prompt, check, *old = run.CASES[project][int(index) - 1]
    edit = kind in run.EDITS
    if not edit:
        prompt += (
            " Return only the answer or UNKNOWN if unsupported. Do not edit files."
        )
    result = {
        **row,
        "kind": kind,
        "capture": [],
        "rounds": 0,
        "input": 0,
        "cached": 0,
        "output": 0,
        "capture_usd": 0,
        "review": None,
        "unnecessary_rounds": None,
        "corrections": None,
        "status": "interrupted",
    }
    dest.mkdir()
    start = time.monotonic()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            root = work / "repo"
            run.checkout(project, root)
            sessions = (
                [] if row["arm"] == "source" else run.history(project, row["mode"])
            )
            start = time.monotonic()
            with arms.memory(row["arm"], work, sessions, result["capture"]) as recall:
                result["capture_seconds"] = time.monotonic() - start
                try:
                    answer = agent.run_agent(
                        config,
                        prompt,
                        agent.repository(root, recall, edit),
                        result,
                        send,
                    )
                    result["answer"] = answer
                finally:
                    result["seconds"] = time.monotonic() - start
                    patch = subprocess.check_output(
                        ["git", "-C", root, "diff", "--no-ext-diff", "--binary"],
                        text=True,
                    )
                    (dest / "change.diff").write_text(patch)
            if edit:
                result.update(score_edit(project, root, check))
                result["status"] = (
                    "review"
                    if patch
                    and result["probe"]["pass"]
                    and result["regression"]["pass"]
                    else "failed"
                )
            else:
                result.update(
                    correct=not patch and answer == check,
                    stale=answer in old,
                    status="scored",
                )
    except Exception as exc:  # noqa: BLE001 - preserve partial usage on any trial failure
        result.update(status="error", error=f"{type(exc).__name__}: {exc}")
    finally:
        result.setdefault("seconds", time.monotonic() - start)
        result["known_usd"] = (
            sum(
                result[k] * config["usd_per_million"][k]
                for k in ("input", "cached", "output")
            )
            / 1e6
        )
        (dest / "result.json").write_text(json.dumps(result, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["fetch", "check", "run"])
    parser.add_argument("--config", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--trial")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    if args.action == "fetch":
        return arms.fetch()
    if args.action == "check":
        return preflight()
    rows = [r for r in run.schedule() if r["id"] == args.trial or args.all]
    if not rows or bool(args.trial) == args.all:
        parser.error("Select one valid --trial or --all")
    if not args.live:
        print(json.dumps({"dry_run": len(rows), "first": rows[0], "last": rows[-1]}))
        return
    if not args.config or not args.out or not os.getenv("BENCH_API_KEY"):
        parser.error("Live runs require --config, --out and BENCH_API_KEY")
    config = json.loads(args.config.read_text())
    if (
        set(config)
        != {
            "model",
            "endpoint",
            "effort",
            "max_turns",
            "max_completion_tokens",
            "seconds",
            "usd_per_million",
        }
        or any(not config[k] for k in ("model", "endpoint", "effort"))
        or any(
            config[k] <= 0 for k in ("max_turns", "seconds", "max_completion_tokens")
        )
        or any(config["usd_per_million"][k] < 0 for k in ("input", "cached", "output"))
    ):
        parser.error("Invalid configuration")
    args.out.mkdir(parents=True, exist_ok=True)
    manifest = args.out / "manifest.json"
    here = Path(__file__).resolve().parent
    files = [
        *here.glob("*.py"),
        here / "competitor.mjs",
        *(here.parents[1] / "brainkm" / "brainkm").rglob("*.py"),
    ]
    lock = {
        "code": hashlib.sha256(
            b"".join(p.read_bytes() for p in sorted(files))
        ).hexdigest(),
        "node": subprocess.check_output(["node", "--version"], text=True).strip(),
        "config": config,
        "competitor": arms.PIN,
        "projects": run.PROJECTS,
        "image": subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{.Id}}", IMAGE], text=True
        ).strip(),
    }
    frozen = json.dumps(lock, sort_keys=True, indent=2)
    if manifest.exists() and manifest.read_text() != frozen:
        parser.error("Run configuration changed")
    manifest.write_text(frozen)
    preflight()
    for row in rows:
        dest = args.out / row["id"]
        if (dest / "result.json").exists():
            continue
        result = trial(row, config, dest)
        print(row["id"], result["status"], flush=True)
        if result["status"] == "error":
            raise SystemExit(result["error"])


if __name__ == "__main__":
    main()

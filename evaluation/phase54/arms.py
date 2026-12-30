"""Trial-local memory adapters. No credentials or user memory stores required."""

import json
import os
import re
import subprocess
from contextlib import contextmanager
from pathlib import Path

from brainkm.bench.bench_db import cleanup_ephemeral_project, ephemeral_project_brain
from brainkm.models.brain_config import BrainConfig
from brainkm.services.hooks import run_session_end
from brainkm.services.memory import list_active_nodes, remember_neuron, supersede_neuron
from brainkm.services.recall import recall_live

PIN = "1813d08cbff6fbd697768382db008b7d3248141a"
UPSTREAM = Path(__file__).resolve().parents[2] / ".pytest_cache/agentmemory-local"


def fetch():
    if not UPSTREAM.exists():
        UPSTREAM.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", UPSTREAM], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            UPSTREAM,
            "fetch",
            "--depth=1",
            "https://github.com/DorianGallo/agentmemory-local.git",
            PIN,
        ],
        check=True,
    )


@contextmanager
def competitor(work, sessions, log):
    for module in (
        "state/stemmer",
        "state/synonyms",
        "state/search-index",
        "functions/compress-synthetic",
    ):
        source = subprocess.check_output(
            ["git", "-C", UPSTREAM, "show", f"{PIN}:src/{module}.ts"], text=True
        )
        # Node's native TS loader needs explicit extensions.
        (work / (Path(module).name + ".ts")).write_text(source.replace('.js"', '.ts"'))
    bridge = Path(__file__).with_name("competitor.mjs").read_text()
    (work / "bridge.mjs").write_text(bridge)
    with subprocess.Popen(
        ["node", "bridge.mjs"],
        cwd=work,
        env={"PATH": os.getenv("PATH")},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as proc:

        def request(**data):
            print(json.dumps(data), file=proc.stdin, flush=True)
            return json.loads(proc.stdout.readline())

        try:
            log.extend(request(sessions=sessions))
            yield lambda q: request(query=q)
        finally:
            proc.terminate()


@contextmanager
def brain(sessions, log):
    conn, _, root = ephemeral_project_brain()
    cfg = BrainConfig(capture={"distill_mode": "rules"})
    ids = {}
    try:
        for i, s in enumerate(sessions, 1):
            if "fact" in s:
                node = remember_neuron(
                    conn, title=s["fact"], content=s["fact"], subtype="decision"
                )
                ids[s["id"]] = node.id
                if s["supersedes"]:
                    supersede_neuron(conn, ids[s["supersedes"]], replacement=node)
                conn.commit()
            else:
                path = root / f"s{i}.jsonl"
                path.write_text(
                    "".join(
                        json.dumps(
                            {
                                "role": role,
                                "message": {
                                    "content": [{"type": "text", "text": value}]
                                },
                            }
                        )
                        + "\n"
                        for role, value in s.items()
                    )
                )
                result = run_session_end(
                    json.dumps({"session_id": f"s{i}", "transcript_path": str(path)}),
                    project_dir=root,
                    config=cfg,
                )
                log.append({"skipped": result.skipped, "reason": result.reason})
        log.extend(
            {"title": n.title, "content": n.content, "kind": n.kind}
            for n in list_active_nodes(conn)
        )

        def search(query):
            hits = recall_live(conn, query, project_dir=root, config=cfg)
            return (
                [n.content or n.title for n in hits.nodes]
                + [c.content for c in hits.session_chunks]
            )[:5]

        yield search
    finally:
        cleanup_ephemeral_project(root, conn)


@contextmanager
def memory(arm, work, sessions, log):
    if arm == "source":
        yield None
    elif arm == "markdown":
        path = work / "decisions.md"
        path.write_text(
            "\n".join(
                f"- {i}. "
                + (s["fact"] if "fact" in s else s["user"] + " " + s["assistant"])
                + (f" (replaces {s['supersedes']})" if s.get("supersedes") else "")
                for i, s in enumerate(sessions, 1)
            )
        )

        def search(query):
            terms = set(re.findall(r"\w+", query.lower()))
            return [
                line
                for line in path.read_text().splitlines()
                if query == "*" or terms.intersection(re.findall(r"\w+", line.lower()))
            ]

        yield search
    else:
        with (
            brain(sessions, log)
            if arm == "brainkm"
            else competitor(work, sessions, log)
        ) as search:
            yield search

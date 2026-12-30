"""Blinded review packets and matched comparisons across complete schedules."""

import argparse
import json
import random
import secrets
from pathlib import Path
from statistics import mean

import run


def packets(root, rows):
    out = root / "blind"
    out.mkdir()
    for row in rows:
        project, index = row["task"].rsplit("-", 1)
        prompt = run.CASES[project][int(index) - 1][1]
        path = root / row["id"]
        token = secrets.token_hex(12)
        (path / "review_id").write_text(token)
        patch = path / "change.diff"
        packet = {
            "prompt": prompt,
            "answer": row.get("answer"),
            "patch": patch.read_text() if patch.exists() else "",
            "trace": row.get("trace", []),
            "rounds": row["rounds"],
            "review": None,
            "corrections": None,
            "unnecessary_rounds": None,
        }
        (out / f"{token}.json").write_text(json.dumps(packet, indent=2))


def reviewed(root, row):
    token = (root / row["id"] / "review_id").read_text()
    packet = json.loads((root / "blind" / f"{token}.json").read_text())
    for name in ("corrections", "unnecessary_rounds"):
        value = packet[name]
        if (
            type(value) is not int
            or value < 0
            or (name == "unnecessary_rounds" and value > row["rounds"])
        ):
            raise ValueError(f"Missing or invalid {name} for {token}")
        row[name] = value
    if row["status"] == "review" and type(packet["review"]) is not bool:
        raise ValueError(f"Missing verdict for {token}")
    row["success"] = row.get("correct", False) or (
        row["status"] == "review" and packet["review"] is True
    )
    return row


def reduction(rows, base):
    # Draw whole tasks within projects. All three repeats stay together.
    groups = []
    for project in run.PROJECTS:
        group = []
        for i in range(1, 11):
            task = f"{project}-{i:02}"
            group.append(
                tuple(
                    sum(r["unnecessary_rounds"] for r in data if r["task"] == task)
                    for data in (rows, base)
                )
            )
        groups.append(group)

    def estimate(pairs):
        new, old = map(sum, zip(*pairs, strict=True))
        return 1 - new / old if old else None

    rng = random.Random(55)
    samples = [
        estimate([p for g in groups for p in rng.choices(g, k=len(g))])
        for _ in range(2000)
    ]
    interval = None
    if None not in samples:
        samples.sort()
        interval = [samples[49], samples[1949]]
    return {
        "fraction": estimate([p for g in groups for p in g]),
        "paired_ci95": interval,
    }


def summary(data):
    for mode in ("seed", "capture"):
        by_arm = {
            a: [r for r in data if r["mode"] == mode and r["arm"] == a]
            for a in run.ARMS
        }
        for arm, rows in by_arm.items():
            edits = [r for r in rows if r["kind"] in run.EDITS]
            passed = sum(r["success"] for r in edits)
            yield {
                "arm": arm,
                "mode": mode,
                "errors": sum(r["status"] == "error" for r in rows),
                "success": {
                    k: mean(r["success"] for r in rows if r["kind"] == k)
                    for k in sorted({r["kind"] for r in rows})
                },
                "stale": sum(r.get("stale", False) for r in rows),
                "totals": {
                    k: sum(r[k] for r in rows)
                    for k in (
                        "input",
                        "cached",
                        "output",
                        "known_usd",
                        "rounds",
                        "unnecessary_rounds",
                        "corrections",
                        "seconds",
                    )
                },
                "known_usd_per_accepted_patch": sum(r["known_usd"] for r in edits)
                / passed
                if passed
                else None,
                "unnecessary_round_reduction_vs_source": reduction(
                    rows, by_arm["source"]
                ),
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["blind", "summary"])
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    rows = []
    for trial in run.schedule():
        row = json.loads((args.root / trial["id"] / "result.json").read_text())
        if not trial.items() <= row.items() or row["status"] == "interrupted":
            raise ValueError(trial["id"])
        rows.append(row)
    if args.action == "blind":
        packets(args.root, rows)
    else:
        print(
            json.dumps(list(summary([reviewed(args.root, r) for r in rows])), indent=2)
        )


if __name__ == "__main__":
    main()

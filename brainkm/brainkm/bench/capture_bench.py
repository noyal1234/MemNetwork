"""Offline accuracy check for memories persisted by automatic rules capture."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from brainkm.bench.bench_db import cleanup_ephemeral_project, ephemeral_project_brain
from brainkm.bench.capture_cases import CHANGES, EXTRA
from brainkm.bench.results import BenchCaseResult, BenchSuiteResult
from brainkm.models.brain_config import BrainConfig
from brainkm.services.capture import capture_transcript_file
from brainkm.services.memory import list_active_nodes

# Each label describes one expected stored memory. Repeated text is scored once.
_SESSIONS = {
    **EXTRA,
    "auth": [
        ("user", "We chose opaque handles instead of cookies for mobile login.", "decision"),
        ("assistant", "Never log refresh tokens in the audit stream.", "rule"),
    ],
    "storage": [
        ("user", "Which database did we choose for the offline client?", None),
        ("assistant", "We decided to use SQLite for the offline client.", "decision"),
        ("assistant", "The offline client synchronizes every fifteen minutes.", "fact"),
    ],
    "retry": [
        ("user", "A race condition caused duplicate deliveries during retries.", "error"),
        ("assistant", "Always acquire the delivery lock before retrying.", "rule"),
    ],
    "repeat": [
        ("user", "Workers must validate the checksum before import.", "rule"),
        ("assistant", "Workers must validate the checksum before import.", None),
    ],
    "questions": [
        ("user", "Should we always archive failed payments after a week?", None),
        ("assistant", "Which storage backend should we choose for snapshots?", None),
    ],
    "proposal": [
        ("user", "Maybe we should choose Kafka for the billing queue.", None),
        ("assistant", "We have not decided on a billing queue yet.", None),
    ],
    "negative_decision": [
        ("user", "We decided not to retry declined card payments.", "decision"),
    ],
    "mixed": [
        ("user", "Can you check the backup policy?", None),
        ("assistant", "We chose incremental backups instead of full snapshots.", "decision"),
        ("assistant", "Backups must use the private network.", "rule"),
    ],
    "chatter": [
        ("user", "Thanks!", None),
        ("assistant", "I'll check.", None),
    ],
}


def run_capture_suite(_db_path: Path) -> BenchSuiteResult:
    conn, db, root = ephemeral_project_brain()
    cases = []
    tp = fp = fn = 0
    try:
        config = BrainConfig(capture={"distill_mode": "rules"})
        for name, rows in _SESSIONS.items():
            transcript = root / f"{name}.jsonl"
            transcript.write_text(
                "".join(
                    json.dumps(
                        {"role": role, "message": {"content": [{"type": "text", "text": text}]}}
                    )
                    + "\n"
                    for role, text, _ in rows
                ),
                encoding="utf-8",
            )
            result = capture_transcript_file(transcript, config=config, db_path=db, session_id=name)
            expected = Counter((label, text) for _, text, label in rows if label)
            active = list_active_nodes(conn, kind="memory")
            actual = Counter(
                (node.subtype, node.content)
                for node in active
                if node.session_id == name and node.subtype != "episode"
            )
            hits = (actual & expected).total()
            extra, missed = (actual - expected).total(), (expected - actual).total()
            tp += hits
            fp += extra
            fn += missed
            cases.append(
                BenchCaseResult(
                    name,
                    not result.skipped
                    and result.chunk_count == len(rows)
                    and not (extra or missed),
                    f"tp={hits} fp={extra} fn={missed} chunks={result.chunk_count}",
                )
            )
        bodies = Counter(n.content for n in active)
        for key, (old, new) in CHANGES.items():
            if f"{key}-correction" in _SESSIONS:
                cases.append(
                    BenchCaseResult(
                        f"replacement/{key}",
                        bodies[old] == 0 and bodies[new] == 1,
                        f"old={bodies[old]} current={bodies[new]}",
                    )
                )
    finally:
        cleanup_ephemeral_project(root, conn)
    for name, denominator in (
        ("precision", tp + fp),
        ("recall", tp + fn),
        ("f1", 2 * tp + fp + fn),
    ):
        value = (2 * tp if name == "f1" else tp) / denominator if denominator else 0.0
        cases.append(BenchCaseResult(name, value == 1, f"{value:.3f} (tp={tp} fp={fp} fn={fn})"))
    return BenchSuiteResult("capture", sum(c.passed for c in cases), len(cases), cases)

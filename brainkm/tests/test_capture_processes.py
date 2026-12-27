"""Exercise cold start, competing ingestion, forced replays and concurrent reads."""

import os
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

from brainkm.db.connection import connect
from brainkm.models.brain_config import BrainConfig
from brainkm.services.capture import capture_transcript_file


def worker(root: Path, index: int, rounds: int):
    db = root / ".brain/brain.db"
    config = BrainConfig(capture={"distill_mode": "rules", "auto_hygiene": False})
    (root / f"ready-{index}").touch()
    deadline = time.monotonic() + 30
    while not (root / "go").exists():
        assert time.monotonic() < deadline
        time.sleep(0.01)
    for i in range(rounds):
        for name in (f"shared-{i}", f"client-{index}-{i}"):
            transcript = root / f"{name}.txt"
            capture_transcript_file(transcript, db_path=db, config=config)
            if name.startswith("client"):
                capture_transcript_file(transcript, db_path=db, config=config, skip_duplicate=False)
            with closing(connect(db)) as conn:
                assert (
                    conn.execute(
                        "SELECT count(*) FROM session_fts WHERE session_fts MATCH 'storage'"
                    ).fetchone()[0]
                    > 0
                )


def test_competing_processes(tmp_path):
    clients = int(os.getenv("BRAINKM_STRESS_CLIENTS", "4"))
    rounds = int(os.getenv("BRAINKM_STRESS_ROUNDS", "2"))
    names = ["shared", *(f"client-{n}" for n in range(clients))]
    for name in names:
        for i in range(rounds):
            (tmp_path / f"{name}-{i}.txt").write_text(
                f"We decided to use SQLite storage for component {name}-{i}."
            )
    processes = []
    try:
        for n in range(clients):
            with (tmp_path / f"{n}.log").open("w") as log:
                processes.append(
                    subprocess.Popen(
                        [sys.executable, __file__, str(tmp_path), str(n), str(rounds)],
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
                )
        deadline = time.monotonic() + 30
        while len(list(tmp_path.glob("ready-*"))) < clients:
            assert time.monotonic() < deadline and all(p.poll() is None for p in processes)
            time.sleep(0.01)
        (tmp_path / "go").touch()
        errors = [
            (tmp_path / f"{n}.log").read_text()
            for n, p in enumerate(processes)
            if p.wait(timeout=120)
        ]
        assert not errors, "\n".join(errors)
    finally:
        for p in processes:
            if p.poll() is None:
                p.kill()
                p.wait()
    expected = (clients + 1) * rounds
    with closing(connect(tmp_path / ".brain/brain.db")) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        for table in ("session_fts", "nodes_fts"):
            conn.execute(f"INSERT INTO {table}({table},rank) VALUES('integrity-check',1)")
        for table in ("session_chunks", "ingested_sessions", "chunk_sources"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == expected
        assert (
            conn.execute(
                "SELECT count(DISTINCT session_id) FROM nodes WHERE source='capture:rules'"
            ).fetchone()[0]
            == expected
        )


if __name__ == "__main__":
    worker(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]))

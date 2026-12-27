"""Capture must be safe to retry and safe to share across clients."""

import json
import subprocess
import sys
from contextlib import closing

import pytest

from brainkm.adapters.redaction import RedactionBlockedError
from brainkm.db.connection import connect
from brainkm.models.brain_config import BrainConfig
from brainkm.services import capture
from brainkm.services.memory import forget_neuron, remember_neuron, supersede_neuron

SECRET = "sk-live-abcdefghijklmnopqrstuvwxyz123456"
DECISION = "We decided to use JWT instead of session cookies for API auth."


def test_mixed_round_is_sanitized_before_provider(brain_db, tmp_path, monkeypatch):
    path = tmp_path / "mixed.jsonl"
    path.write_text(
        "\n".join(
            json.dumps({"role": role, "message": {"content": [{"type": "text", "text": text}]}})
            for role, text in [("user", DECISION), ("assistant", f"Use key {SECRET} for staging")]
        )
    )
    seen = []

    def inspect(adapter, rounds, **kwargs):
        seen.extend(r.combined_text for r in rounds)
        return [], adapter.mode

    monkeypatch.setattr(capture, "distill_rounds_with_timeout", inspect)
    capture.capture_transcript_file(path, db_path=brain_db)
    assert seen == [f"USER: {DECISION}"]


def test_other_writer_can_commit_during_distill(brain_db, tmp_path, monkeypatch):
    path = tmp_path / "session.txt"
    path.write_text(DECISION)

    def inspect(adapter, rounds, **kwargs):
        # A hook has its own process and cannot share the MCP write queue.
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import sqlite3, sys\n"
                "with sqlite3.connect(sys.argv[1], timeout=0.1) as db:\n"
                "    db.execute('CREATE TABLE concurrent_probe (id INTEGER)')\n"
                "    db.execute('INSERT INTO concurrent_probe VALUES (1)')",
                str(brain_db),
            ],
            check=True,
            timeout=5,
        )
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(capture, "distill_rounds_with_timeout", inspect)
    with pytest.raises(RuntimeError, match="provider unavailable"):
        capture.capture_transcript_file(path, db_path=brain_db)
    with closing(connect(brain_db)) as conn:
        assert conn.execute("SELECT count(*) FROM session_chunks").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM ingested_sessions").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM concurrent_probe").fetchone()[0] == 1


def test_checkpoint_replay_and_append_preserve_distinct_positions(brain_db, tmp_path):
    path = tmp_path / "session.txt"
    for text in [DECISION, DECISION, DECISION + "\n\n" + DECISION]:
        path.write_text(text)
        capture.capture_transcript_file(path, db_path=brain_db, skip_duplicate=False)
    with closing(connect(brain_db)) as conn:
        assert conn.execute("SELECT count(*) FROM session_chunks").fetchone()[0] == 2
        assert (
            conn.execute(
                "SELECT count(*) FROM session_fts WHERE session_fts MATCH 'JWT'"
            ).fetchone()[0]
            == 2
        )
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("enabled", [True, False])
def test_capture_semantic_indexing(brain_db, tmp_path, enabled, monkeypatch):
    from brainkm.adapters.embeddings import HashingEmbedder

    monkeypatch.setattr("brainkm.services.semantic.get_embedder", lambda **kw: HashingEmbedder())
    path = tmp_path / "session.txt"
    path.write_text(DECISION)
    cfg = BrainConfig(capture={"distill_mode": "rules"}, semantic=enabled)
    result = capture.capture_transcript_file(path, db_path=brain_db, config=cfg)
    assert result.neuron_count > 0
    with closing(connect(brain_db)) as conn:
        count = conn.execute(
            "SELECT count(*) FROM node_embeddings e JOIN nodes n ON e.node_id=n.id "
            "WHERE n.source='capture:rules'"
        ).fetchone()[0]
        assert count == (result.neuron_count if enabled else 0)


@pytest.mark.parametrize("field", ["reason", "reasoning", "rejected_alternatives"])
def test_reject_sensitive_audit_metadata_before_mutation(brain_db, field):
    with closing(connect(brain_db)) as conn:
        old = remember_neuron(conn, title="First decision", content=DECISION)
        with pytest.raises(RedactionBlockedError):
            if field == "reason":
                forget_neuron(conn, old.id, reason=SECRET)
            else:
                value = [SECRET] if field == "rejected_alternatives" else SECRET
                supersede_neuron(conn, old.id, title="Replacement", **{field: value})
        assert conn.execute("SELECT count(*) FROM nodes").fetchone()[0] == 1
        assert conn.execute("SELECT valid_until FROM nodes").fetchone()[0] is None


def test_growing_session_distills_only_changed_rounds(brain_db, tmp_path, monkeypatch):
    path = tmp_path / "session.txt"
    seen = []

    def inspect(adapter, rounds, **kwargs):
        seen.append([r.round_index for r in rounds])
        return [], adapter.mode

    monkeypatch.setattr(capture, "distill_rounds_with_timeout", inspect)
    for text in [DECISION, DECISION + "\n\nA second round with a different decision."]:
        path.write_text(text)
        capture.capture_transcript_file(path, db_path=brain_db)
    assert seen == [[0], [1]]


def test_concurrent_capture_rechecks_fingerprint_under_lock(brain_db, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "same.txt"
    path.write_text(DECISION)
    barrier = Barrier(2)

    def inspect(adapter, rounds, **kwargs):
        barrier.wait(timeout=5)
        return [], adapter.mode

    monkeypatch.setattr(capture, "distill_rounds_with_timeout", inspect)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [
            pool.submit(capture.capture_transcript_file, path, db_path=brain_db) for _ in range(2)
        ]
        assert sorted(job.result().skipped for job in jobs) == [False, True]
    with closing(connect(brain_db)) as conn:
        assert conn.execute("SELECT count(*) FROM session_chunks").fetchone()[0] == 1


def test_install_another_client_preserves_provider(tmp_path):
    from brainkm.services.config_loader import load_brain_config, save_brain_config
    from brainkm.services.install import run_install

    save_brain_config(tmp_path, BrainConfig(capture={"distill_mode": "ollama"}))
    run_install(tmp_path, dev=True, force=True, client="codex", no_graph=True)
    assert load_brain_config(tmp_path).capture.distill_mode == "ollama"

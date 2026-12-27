"""Legacy transcript replays, memory history, and rollback safety."""

import sqlite3
from contextlib import closing

import pytest

from brainkm.db.connection import connect
from brainkm.models.brain_config import BrainConfig
from brainkm.services import duplicate_repair
from brainkm.services.duplicate_repair import repair_duplicates
from brainkm.services.handover import run_handover
from brainkm.services.memory import new_ulid, remember_neuron


def _batch(conn, session, stamp, *messages):
    ids = []
    for message in messages:
        ids.append(new_ulid())
        conn.execute(
            "INSERT INTO session_chunks VALUES (?, ?, 'user', ?, ?)",
            (ids[-1], session, message, stamp),
        )
    return ids


def _note(conn, session="a", source="capture:rules", body="Use the local queue"):
    return remember_neuron(
        conn, title="Queue policy", content=body, session_id=session, source=source
    ).id


def test_preview_apply_and_retry(brain_db, tmp_path):
    with closing(connect(brain_db)) as conn:
        old = _batch(conn, "a", "1", "repeat", "repeat")
        keep = _batch(conn, "a", "2", "repeat", "repeat", "added")
        first, other = _note(conn), _note(conn)
        conn.execute("UPDATE nodes SET user_pinned=1 WHERE id=?", (first,))
        for chunk, node in [(old[0], first), (keep[0], first), (old[1], other)]:
            conn.execute("INSERT INTO chunk_sources VALUES (?, ?, 't')", (chunk, node))
        _note(conn, session="b")
        _note(conn, source="mcp_remember")
        _note(conn, body="Use the remote queue")
        conn.commit()
    preview = repair_duplicates(tmp_path)
    assert (preview.chunks, preview.memories, preview.backup) == (2, 1, None)
    result = repair_duplicates(tmp_path, apply=True)
    assert result.backup and result.backup.is_file()
    with closing(connect(result.backup)) as backup:
        assert backup.execute("SELECT count(*) FROM session_chunks").fetchone()[0] == 5
        assert (
            backup.execute("SELECT count(*) FROM nodes WHERE valid_until IS NULL").fetchone()[0]
            == 5
        )
    with closing(connect(brain_db)) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM session_fts WHERE session_fts MATCH 'repeat'"
            ).fetchone()[0]
            == 2
        )
        assert (
            conn.execute("SELECT count(*) FROM nodes WHERE valid_until IS NULL").fetchone()[0] == 4
        )
        assert conn.execute("SELECT valid_until FROM nodes WHERE id=?", (other,)).fetchone()[0]
        assert {
            r[0]
            for r in conn.execute("SELECT chunk_id FROM chunk_sources WHERE neuron_id=?", (first,))
        } == set(keep[:2])
        assert conn.execute(
            "SELECT 1 FROM edges WHERE from_id=? AND to_id=? AND relationship='supersedes'",
            (first, other),
        ).fetchone()
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    retry = repair_duplicates(tmp_path, apply=True)
    assert (retry.chunks, retry.memories, retry.backup) == (0, 0, None)


def test_ambiguous_histories_and_pins_are_untouched(brain_db, tmp_path):
    with closing(connect(brain_db)) as conn:
        _batch(conn, "a", "1", "shared", "left")
        _batch(conn, "a", "2", "shared", "right")
        _batch(conn, "b", "1", "shared", "left")
        _note(conn)
        _note(conn)
        conn.execute("UPDATE nodes SET user_pinned=1")
        conn.commit()
    assert repair_duplicates(tmp_path, apply=True) == duplicate_repair.DuplicateRepair(0, 0)


def test_failure_rolls_back_chunks_and_links(brain_db, tmp_path, monkeypatch):
    with closing(connect(brain_db)) as conn:
        _batch(conn, "a", "1", "repeat")
        (chunk,) = _batch(conn, "a", "2", "repeat")
        _note(conn)
        conn.execute("INSERT INTO chunk_sources VALUES (?,?, 't')", (chunk, _note(conn)))
        conn.commit()

    def fail(*args, **kwargs):
        raise RuntimeError("simulated write failure")

    monkeypatch.setattr(duplicate_repair, "supersede_neuron", fail)
    with pytest.raises(RuntimeError, match="simulated"):
        repair_duplicates(tmp_path, apply=True)
    with closing(connect(brain_db)) as conn:
        assert conn.execute("SELECT chunk_id FROM chunk_sources").fetchone()[0] == chunk
        assert conn.execute("SELECT count(*) FROM session_chunks").fetchone()[0] == 2


def test_no_database_is_created_by_preview_or_apply(tmp_path):
    for apply in (False, True):
        with pytest.raises(sqlite3.OperationalError):
            repair_duplicates(tmp_path, apply=apply)
    assert not (tmp_path / ".brain").exists()


def test_replay_after_repair_reuses_legacy_ids(brain_db, tmp_path):
    import json

    message = "Could you check the state of the staging queue?"
    path = tmp_path / "legacy.jsonl"
    path.write_text(
        json.dumps({"role": "user", "message": {"content": [{"type": "text", "text": message}]}})
    )
    with closing(connect(brain_db)) as conn:
        _batch(conn, "legacy", "1", message)
        _batch(conn, "legacy", "2", message)
        conn.commit()
    assert repair_duplicates(tmp_path, apply=True).chunks == 1
    for _ in range(3):
        run_handover(
            path,
            project_dir=tmp_path,
            session_id="legacy",
            config=BrainConfig(handover={"export_markdown": False}),
        )
    with closing(connect(brain_db)) as conn:
        assert conn.execute("SELECT count(*) FROM session_chunks").fetchone()[0] == 1
        assert (
            conn.execute("SELECT count(*) FROM nodes WHERE source='handover:context'").fetchone()[0]
            == 1
        )


def test_old_session_replay_survives_recent_memory_limit(brain_db, tmp_path):
    from brainkm.services.capture import capture_transcript_file

    transcript = tmp_path / "early.txt"
    transcript.write_text("We decided to use SQLite storage for component alpha.")
    assert capture_transcript_file(transcript, db_path=brain_db).neuron_count == 1
    with closing(connect(brain_db)) as conn:
        for i in range(501):
            _note(conn, session="other", body=f"Recent note {i}")
        conn.commit()
    replay = capture_transcript_file(transcript, db_path=brain_db, skip_duplicate=False)
    assert replay.neuron_count == 0

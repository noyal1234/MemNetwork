"""Shared write-path guarantees for MCP and automatic capture."""

from contextlib import closing

from brainkm.db.connection import connect
from brainkm.models.schemas import RememberRequest
from brainkm.tools.dispatch import handle_remember


def test_concepts_only_use_stored_tags(brain_db):
    marker = "syntheticcredential1234567890"
    with closing(connect(brain_db)) as conn:
        result = handle_remember(
            conn,
            RememberRequest(
                title="Authorization policy",
                body="Keep credentials outside the repository.",
                tags=["security", f"Header Authorization: Bearer {marker}"],
            ),
        )
        tags = conn.execute("SELECT tags FROM nodes WHERE id=?", (result.node_id,)).fetchone()[0]
        assert marker not in tags
        concepts = {row[0] for row in conn.execute("SELECT id FROM nodes WHERE kind='concept'")}
        assert "concept:security" in concepts
        assert not any(marker in node_id for node_id in concepts)


def test_failed_provenance_preserves_caller_transaction(brain_db):
    import sqlite3

    import pytest

    from brainkm.models.brain_config import BrainConfig
    from brainkm.services.memory_writer import write_indexed_memory

    with closing(connect(brain_db)) as conn:
        kwargs = dict(
            config=BrainConfig(),
            title="Queue policy",
            content="Use one writer per queue.",
            subtype="decision",
            source="capture:rules",
            session_id="session",
            tags=["queue"],
        )
        with pytest.raises(sqlite3.IntegrityError):
            write_indexed_memory(conn, **kwargs, chunk_ids=["missing-source"])
        assert not conn.in_transaction
        assert not conn.execute("SELECT 1 FROM nodes").fetchone()

        record, _ = write_indexed_memory(conn, **kwargs)
        assert conn.in_transaction
        with pytest.raises(sqlite3.IntegrityError):
            write_indexed_memory(conn, **kwargs, chunk_ids=["missing-source"])
        assert conn.in_transaction
        assert [r[0] for r in conn.execute("SELECT id FROM nodes WHERE kind='memory'")] == [
            record.id
        ]
        conn.rollback()
        for table in ("nodes", "edges", "audit_log"):
            assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()


def test_observation_promotion_retries_without_duplicates(brain_db, tmp_path, monkeypatch):
    from brainkm.models.brain_config import BrainConfig
    from brainkm.services.memory_writer import write_memory
    from brainkm.services.observe import promote_session_observations

    def fail(*args, **kwargs):
        raise RuntimeError("simulated failure")

    with closing(connect(brain_db)) as conn:
        raw, _ = write_memory(
            conn,
            title="tool: Edit middleware.py",
            content="Updated the authentication middleware to reject invalid sessions.",
            source="auto_observe",
            session_id="s",
            subtype="observation",
            tags=["middleware"],
            index_links=False,
        )
        kwargs = dict(session_id="s", config=BrainConfig(), project_dir=tmp_path)
        for target in ("neuron_index.index_neuron_links", "observe.enqueue_for_review"):
            with monkeypatch.context() as patch:
                patch.setattr("brainkm.services." + target, fail)
                result = promote_session_observations(conn, **kwargs)
                assert result.promoted == result.archived == 0
                assert conn.execute("SELECT count(*) FROM nodes").fetchone()[0] == 1
                assert conn.execute("SELECT valid_until FROM nodes").fetchone()[0] is None
                assert not conn.execute("SELECT 1 FROM edges").fetchone()
        result = promote_session_observations(conn, **kwargs)
        assert result.promoted == result.archived == 1
        assert promote_session_observations(conn, **kwargs).scanned == 0
        assert (
            conn.execute(
                "SELECT count(*) FROM edges WHERE relationship='distilled_from' AND to_id=?",
                (raw.id,),
            ).fetchone()[0]
            == 1
        )
        assert conn.execute("SELECT 1 FROM nodes WHERE id='concept:middleware'").fetchone()

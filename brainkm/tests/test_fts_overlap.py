"""Tests for FTS query-token overlap filtering."""

from __future__ import annotations

import sqlite3

from brainkm.db.connection import connect
from brainkm.db.migrate import migrate
from brainkm.services.search import (
    count_token_overlap,
    filter_fts_hits_by_overlap,
    fts_search_nodes,
    query_tokens,
)
from tests.conftest import insert_node


def test_query_tokens_lowercase() -> None:
    assert query_tokens("GPU Machine Learning") == ["gpu", "machine", "learning"]


def test_count_token_overlap_word_boundary() -> None:
    assert count_token_overlap(["learning"], "Co-activation learning edges") == 1
    assert count_token_overlap(["learning"], "Co-activation edges") == 0


def test_filter_fts_drops_single_token_collision(brain_db) -> None:
    conn = connect(brain_db)
    try:
        insert_node(
            conn,
            node_id="theme",
            subtype="fact",
            title="Co-activation learning",
            content="co_activated edges increment when neurons appear together",
        )
        insert_node(
            conn,
            node_id="noise",
            subtype="fact",
            title="GPU cluster training",
            content="Machine learning training uses eight A100 GPUs",
        )
        conn.commit()
        hits = fts_search_nodes(conn, "machine learning gpu cluster training", limit=10)
        filtered = filter_fts_hits_by_overlap(conn, hits, "machine learning gpu cluster training")
        ids = {node_id for node_id, _ in filtered}
        assert "noise" in ids
        assert "theme" not in ids
    finally:
        conn.close()


def test_filter_skipped_for_single_token_query(tmp_path) -> None:
    db_path = tmp_path / ".brain" / "brain.db"
    migrate(db_path=db_path, run_integrity_check=False)
    conn = connect(db_path)
    try:
        insert_node(
            conn,
            node_id="a",
            subtype="fact",
            title="auth module",
            content="authentication",
        )
        conn.commit()
        hits = fts_search_nodes(conn, "auth", limit=5)
        assert hits
    finally:
        conn.close()


def test_delegation_query_keeps_topic_anchor(brain_db):
    conn = connect(brain_db)
    try:
        insert_node(conn, node_id="match", title="Webhook dispatch", content="Dispatch to services")
        insert_node(conn, node_id="noise", title="Webhook format", content="JSON only")
        insert_node(conn, node_id="unrelated", title="Dispatch and delegate", content="Queues")
        hits = fts_search_nodes(conn, "Where do webhook handlers delegate requests?")
        assert [node_id for node_id, _ in hits] == ["match"]
    finally:
        conn.close()


def test_repeated_terms_cannot_supply_missing_anchor(brain_db):
    conn = connect(brain_db)
    try:
        insert_node(conn, node_id="partial", title="Webhook payload")
        insert_node(conn, node_id="full", title="Webhook retry policy")
        hits = fts_search_nodes(conn, "webhook Webhook retry")
        assert [node_id for node_id, _ in hits] == ["full"]
        assert len(fts_search_nodes(conn, "webhook Webhook")) == 2
    finally:
        conn.close()


def test_overlap_filter_batches_reads_and_preserves_scores(brain_db):
    conn = connect(brain_db)
    try:
        hits = [(str(i), -float(i)) for i in reversed(range(20))]
        for node_id, _ in hits:
            insert_node(conn, node_id=node_id, title="Webhook retry policy")
        queries = []
        conn.set_trace_callback(queries.append)
        assert filter_fts_hits_by_overlap(conn, hits + [("absent", -1)], "webhook retry") == hits
        assert len(queries) == 1
        queries.clear()
        conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 7)
        assert filter_fts_hits_by_overlap(conn, hits, "webhook retry") == hits
        assert len(queries) == 3
    finally:
        conn.close()

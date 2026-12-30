"""Hybrid history retrieval, including upgrade and isolation of live data."""

from contextlib import closing
from importlib import import_module

from brainkm.db.connection import connect
from brainkm.db.dialogue_repository import has_long_archive
from brainkm.models.brain_config import BrainConfig, RecallConfig
from brainkm.services.context_pack import compile_context_pack
from brainkm.services.recall import recall_live
from brainkm.services.retrieval.dialogue import OPENING_CHARS, prefer_opening
from brainkm.services.retrieval.lexical import fts_search_nodes
from tests.conftest import insert_node

BODY = "[user] I like archery.\n[assistant] " + "filler " * 620 + "\n[user] My telescope is purple."


def add(conn, content=BODY):
    insert_node(conn, node_id="chat", title="Trip", subtype="context", content=content)


def opening_ids(conn, word):
    return [k for k, _ in fts_search_nodes(conn, word, opening=True)]


def test_upgrade_backfill_and_maintenance(tmp_path, monkeypatch):
    db = tmp_path / "old.db"
    migrations = import_module("brainkm.db.migrate")
    files = migrations._migration_files()
    with monkeypatch.context() as m:
        m.setattr(migrations, "_migration_files", lambda: [p for p in files if p.name < "014"])
        migrations.migrate(db_path=db)
    with closing(connect(db)) as conn:
        add(conn)
        conn.commit()
        assert not has_long_archive(conn)
    migrations.migrate(db_path=db)
    with closing(connect(db)) as conn:
        assert has_long_archive(conn)
        assert opening_ids(conn, "archery") == ["chat"]
        assert not opening_ids(conn, "telescope")
        assert not opening_ids(conn, "archery telescope")
        assert fts_search_nodes(conn, "telescope")
        conn.execute("UPDATE nodes SET content=?", (BODY.replace("archery", "fencing"),))
        assert not opening_ids(conn, "archery")
        assert opening_ids(conn, "fencing") == ["chat"]
        conn.execute("UPDATE nodes SET valid_until='2025-03-05'")
        assert not opening_ids(conn, "fencing")
        assert not has_long_archive(conn)
        conn.execute("UPDATE nodes SET valid_until=NULL")
        assert opening_ids(conn, "fencing") == ["chat"]
        conn.execute("UPDATE nodes SET subtype='fact'")
        assert not opening_ids(conn, "fencing")
        conn.execute("UPDATE nodes SET subtype='context'")
        assert opening_ids(conn, "fencing") == ["chat"]
        conn.execute("DELETE FROM nodes")
        assert not opening_ids(conn, "fencing")
        conn.execute("INSERT INTO openings_fts(openings_fts,rank) VALUES('integrity-check',1)")


def test_mixed_project_and_short_history_use_normal_search(brain_db):
    with closing(connect(brain_db)) as conn:
        add(conn, BODY[:OPENING_CHARS])
        assert not has_long_archive(conn)
        conn.execute("UPDATE nodes SET content=?", (BODY,))
        assert prefer_opening(conn, "Any tips for my archery session?")
        assert not prefer_opening(conn, "What color is my telescope?")
        insert_node(conn, node_id="other", title="Notes", subtype="context", content="plain note")
        assert not has_long_archive(conn)
        conn.execute("DELETE FROM nodes WHERE id='other'")
        insert_node(conn, node_id="project", title="Deployment")
        assert not prefer_opening(conn, "Any tips for archery?")


def test_late_only_match_retries_once_and_respects_config(brain_db):
    q = "Any tips for my purple telescope?"
    with closing(connect(brain_db)) as conn:
        add(conn)
        cfg = RecallConfig(abstain_on_low_confidence=False)
        sql = []
        conn.set_trace_callback(sql.append)
        assert recall_live(conn, q, recall=cfg).nodes[0].node_id == "chat"
        assert sum("WHERE openings_fts MATCH" in s for s in sql) == 1
        assert sum("WHERE nodes_fts MATCH" in s for s in sql) == 1
        sql.clear()
        pack = compile_context_pack(conn, q, config=BrainConfig(recall=cfg))
        assert "purple" in pack.pack_text
        assert pack.truncation.tokens_used <= 1500
        assert any("WHERE openings_fts MATCH" in s for s in sql)
        sql.clear()
        cfg.hybrid_history = False
        assert recall_live(conn, q, recall=cfg).nodes
        assert not any("WHERE openings_fts MATCH" in s for s in sql)
        strict = RecallConfig(abstain_mode="absolute", min_recall_score=100)
        assert not recall_live(conn, q, recall=strict).nodes


def test_opening_does_not_bypass_outbound_gate(brain_db):
    with closing(connect(brain_db)) as conn:
        add(conn, BODY + "\n[tool_use:private]")
        cfg = BrainConfig(recall=RecallConfig(abstain_on_low_confidence=False))
        pack = compile_context_pack(conn, "Any tips for archery?", config=cfg)
        assert "chat" not in pack.truncation.included_ids

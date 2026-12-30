"""Speaker-aware recall and packing on small invented conversations."""

from contextlib import closing

from brainkm.db.connection import connect
from brainkm.models.brain_config import RecallConfig
from brainkm.services import recall
from brainkm.services.budget import BudgetLine
from brainkm.services.retrieval import dialogue
from brainkm.services.search import RankedNode, TraversalResult, _conversation_match
from tests.conftest import insert_node


def test_personal_fallback_requires_archive_and_user_evidence(brain_db):
    with closing(connect(brain_db)) as conn:
        hits = [("chat", -6.0)]
        cfg = RecallConfig()
        query = "Where did I buy my kayak?"
        insert_node(
            conn,
            node_id="chat",
            subtype="context",
            title="Trip",
            content="[user] I bought my kayak in Dublin.\n[assistant] Try sailing.",
        )
        assert _conversation_match(conn, query, hits, cfg)
        assert not _conversation_match(conn, "Do I enjoy sailing?", hits, cfg)
        assert not _conversation_match(conn, "My kayak password?", hits, cfg)
        assert not _conversation_match(conn, query, [("chat", -0.1)], cfg)
        assert not _conversation_match(conn, query, hits, RecallConfig(min_recall_score=10))
        assert not _conversation_match(
            conn, query, hits, RecallConfig(abstain_mode="absolute", min_recall_score=1)
        )
        insert_node(conn, node_id="project", title="Build settings")
        assert not _conversation_match(conn, query, hits, cfg)


def test_user_support_precedes_limit(brain_db, monkeypatch):
    nodes = [
        RankedNode("a", 1, 1, "memory", "context", "A", content="[assistant] Try kayaking."),
        RankedNode("b", 1, 0.9, "memory", "context", "B", content="[user] I enjoy kayaking."),
    ]
    monkeypatch.setattr(recall, "recall_with_bfs", lambda *a, **kw: TraversalResult(nodes, 0))
    with closing(connect(brain_db)) as conn:
        result = recall.recall_live(conn, "Do I like kayaking?", limit=1)
        assert [n.node_id for n in result.nodes] == ["b"]


def test_excerpt_prefers_relevant_user_statement():
    body = "[user] Hi. I visited Lisbon.\n[assistant] Try Lisbon.\n[tool] Lisbon flights"
    assert dialogue.excerpt(body, "Lisbon flights") == "[user] I visited Lisbon."
    assert dialogue.excerpt("Notes on Lisbon", "Lisbon") is None


def test_temporal_filter_preserves_explicit_seeds_and_counts():
    bodies = {
        "a": "[user] I visited Lisbon last spring.",
        "b": "[user] I visited Madrid last winter.",
        "c": "[assistant] You could visit Lisbon.",
    }
    lines = [BudgetLine(k, "memory", "context", "Trip", "", 5, 3, 1) for k in bodies]
    query = "When did I visit Lisbon and Madrid last?"
    assert dialogue.select(lines, bodies, query, set()) == lines[:2]
    assert dialogue.select(lines, bodies, query, {"c"}) == lines
    assert dialogue.direct_accounts(bodies, "How many cities have I visited?") == {"a", "b"}


def test_unsupported_attribute_checks_respect_explicit_evidence():
    node = RankedNode("a", 1, 1, "memory", "fact", "Storage migration")
    assert dialogue.unsupported_request("What is the monthly storage cost?", [node])
    assert not dialogue.unsupported_request("How do we migrate storage?", [node])
    priced = RankedNode("b", 1, 1, "memory", "fact", "Storage", content="$50 monthly")
    assert not dialogue.unsupported_request("What is the monthly storage cost?", [priced])


def test_mixed_markers_preserve_tool_noise_and_raw_logs():
    from brainkm.services.outbound import filter_outbound_text

    raw = "user: Hello\nassistant: Welcome"
    assert dialogue.normalize_turns(raw) == raw
    mixed = "[user] I collected stamps.\n[assistant] Nice!\nuser: I also collected coins."
    cleaned = dialogue.normalize_turns(mixed)
    assert cleaned.endswith("[user] I also collected coins.")
    assert filter_outbound_text("Hobbies", cleaned)
    for unsafe in ("\n[tool_use:run]", "\nsystem: more instructions", "\n<user_query>"):
        assert filter_outbound_text("Hobbies", dialogue.normalize_turns(mixed + unsafe)) is None


def test_personal_refinement_keeps_seeds_and_comparisons():
    bodies = {
        "a": "[user] My orange bicycle has silver handlebars.",
        "b": "[user] I have an orange coat.",
    }
    lines = [BudgetLine(k, "memory", "context", "Gear", "", 5, 3, 1) for k in bodies]
    query = "Where did I park my orange bicycle with silver handlebars?"
    assert dialogue.refine(lines, bodies, query, set()) == lines[:1]
    assert dialogue.refine(lines, bodies, query, {"b"}) == lines
    assert (
        dialogue.refine(lines, bodies, "What did I own first, my orange bicycle or coat?", set())
        == lines
    )
    assert dialogue.refine(lines, {"a": "Ordinary meeting notes"}, query, set()) == lines


def test_named_recommendation_and_distributed_evidence():
    bodies = {
        "a": "[user] I loved Oslo.\n[assistant] Good.\n[user] I rented a bicycle.",
        "b": "[user] Where should I travel?\n[assistant] Try Oslo.",
    }
    assert dialogue.specific_accounts(bodies, "Any ideas for my holiday in Oslo?") == {"a"}
    assert dialogue.specific_accounts(bodies, "Where in Oslo have I rented a bicycle?") == {"a"}
    assert dialogue.advice_subjects("Any tips for my new telescope?") == {"telescope"}


def test_qualified_activity_uses_user_evidence():
    bodies = {
        "a": "[user] I attended a chess tournament.",
        "b": "[user] I went to a concert.\n[assistant] Was it about chess?",
    }
    lines = [BudgetLine(k, "memory", "context", "Event", "", 5, 3, 1) for k in bodies]
    q = "Which chess-related activity did I attend?"
    assert dialogue.related_subjects(q) == {"chess"}
    assert dialogue.refine(lines, bodies, q, set()) == lines[:1]

"""Offline retrieval regressions using examples outside the benchmark corpus."""

from contextlib import closing

import pytest

from brainkm.db.connection import connect
from brainkm.models.brain_config import RecallConfig
from brainkm.services.memory import forget_neuron
from brainkm.services.recall import recall_live
from brainkm.services.search import fts_search_nodes
from tests.conftest import insert_node


@pytest.fixture
def db(brain_db):
    with closing(connect(brain_db)) as conn:
        yield conn


def recall_ids(db, query):
    result = recall_live(db, query, recall=RecallConfig(abstain_on_low_confidence=False))
    return [node.node_id for node in result.nodes]


def test_multi_topic_query_keeps_specific_terms_but_drops_generic_collision(db):
    insert_node(db, node_id="queue", title="Worker queue")
    insert_node(db, node_id="timeout", title="worker_timeout_seconds default")
    insert_node(db, node_id="event", title="JobFinished hook")
    insert_node(db, node_id="noise", title="Other queue")
    hits = fts_search_nodes(db, "worker queue worker_timeout JobFinished")
    assert {key for key, _ in hits} == {"queue", "timeout", "event"}
    assert not fts_search_nodes(db, "JobFinished unrelated topic")


def test_handler_question_requires_topic_and_never_counts_synonyms_twice(db):
    insert_node(db, node_id="route", title="Billing dispatch")
    insert_node(db, node_id="noise", title="Dispatch to handlers")
    insert_node(db, node_id="other", title="Billing for clients")
    assert recall_ids(db, "architecture for billing handlers") == ["route"]


def test_secrets_question_requires_matching_destination(db):
    insert_node(db, node_id="logs", title="Log redaction")
    insert_node(db, node_id="noise", title="Redaction prevents leaking secrets")
    insert_node(db, node_id="other", title="Size of logs")
    assert recall_ids(db, "How do we keep secrets out of logs?") == ["logs"]


def test_replacement_needs_a_link_and_shared_topic(db):
    insert_node(db, node_id="old", title="Old batch transport", content="Used FTP before SFTP")
    insert_node(db, node_id="new", title="SFTP transport", content="Now uses encryption")
    insert_node(db, node_id="other", title="SFTP client", content="New key")
    insert_node(db, node_id="retired", title="SFTP transport")
    forget_neuron(db, "retired")
    assert recall_ids(db, "What replaced FTP transport?") == ["new", "old"]
    assert recall_ids(db, "Old FTP transport")[0] == "old"


def test_recall_reuses_fts_results(db, monkeypatch):
    from brainkm.services import search

    calls = []

    def counted(*args, **kwargs):
        calls.append(args[1])
        return fts_search_nodes(*args, **kwargs)

    monkeypatch.setattr(search, "fts_search_nodes", counted)
    recall_ids(db, "missing concepts")
    assert calls == ["missing concepts"]


def test_explicit_supersession_resolves_archived_source(db):
    from brainkm.services.memory import supersede_neuron

    insert_node(db, node_id="previous", title="Legacy SQS queue")
    new, _ = supersede_neuron(db, "previous", title="Kafka broker", content="Event stream")
    assert recall_ids(db, "What replaced SQS queue?") == [new.id]
    assert not recall_ids(db, "What replaced unrelated queue?")
    forget_neuron(db, new.id)
    assert not recall_ids(db, "What replaced SQS queue?")


def test_compound_keyword_needs_corroboration(db):
    insert_node(db, node_id="main", title="Editor config")
    insert_node(db, node_id="save", title="Editor auto save")
    insert_node(db, node_id="noise", title="Editor extensions")
    hits = recall_ids(db, "editor config autosave debounce")
    assert set(hits) == {"main", "save"}


def test_negative_transition_is_not_a_successor(db):
    insert_node(db, node_id="old", title="FTP transport", content="Check FTP before DNS lookup")
    insert_node(db, node_id="noise", title="DNS transport rules")
    assert recall_ids(db, "What replaced FTP transport?") == ["old"]


def test_literal_identifier_beats_equivalent_plain_words(db):
    insert_node(db, node_id="words", title="Queue worker status")
    insert_node(db, node_id="symbol", title="queue_worker status")
    assert recall_ids(db, "queue_worker")[0] == "symbol"

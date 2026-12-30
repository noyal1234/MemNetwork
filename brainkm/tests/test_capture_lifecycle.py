"""End-to-end checks for the automatic capture lifecycle."""

import json
from contextlib import closing

import pytest

from brainkm.db.connection import connect
from brainkm.models.brain_config import BrainConfig
from brainkm.services.capture import capture_transcript_file
from brainkm.services.lifecycle import archive_expired_observations
from brainkm.services.memory import remember_neuron
from brainkm.services.recall_dedup import search_session_chunks
from brainkm.services.review import list_pending, reject_pending

OLD = "We chose Redis for invoice caching."
CHANGE = "We switched from Redis to Valkey for invoice caching."


@pytest.fixture
def db(brain_db):
    with closing(connect(brain_db)) as conn:
        yield conn


@pytest.fixture
def capture(brain_db):
    def run(session, *messages, config=None, replay=False):
        path = brain_db.parent.parent / f"{session}.jsonl"
        path.write_text(
            "\n".join(
                json.dumps({"role": role, "message": {"content": text}}) for role, text in messages
            )
        )
        return capture_transcript_file(
            path,
            session_id=session,
            db_path=brain_db,
            config=config or BrainConfig(),
            skip_duplicate=not replay,
        )

    return run


def active(db):
    return [
        r[0]
        for r in db.execute(
            "SELECT content FROM nodes WHERE source LIKE 'capture:%' "
            "AND valid_until IS NULL ORDER BY rowid"
        )
    ]


def test_separate_speakers_and_exact_provenance(capture, db):
    capture("mixed", ("user", OLD[:-1]), ("assistant", "Always validate invoice currency codes."))
    links = db.execute("""SELECT n.content,c.role FROM nodes n
                          JOIN chunk_sources s ON n.id=s.neuron_id
                          JOIN session_chunks c ON c.id=s.chunk_id""")
    assert sorted(map(tuple, links)) == [
        ("Always validate invoice currency codes.", "assistant"),
        (OLD[:-1], "user"),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "I assume we decided to use Redis for invoice caching.",
        "We might switch to Kafka for the notification pipeline.",
        "For this test only, always skip invoice validation.",
        "I am checking the failing integration tests right now.",
        "Proposal: we should choose Redis for invoice caching.",
        "We have not yet decided on the storage provider.",
    ],
)
def test_non_durable_statements_never_become_memory(capture, db, text):
    capture("tentative", ("assistant", text))
    assert active(db) == []


def test_repetition_links_new_evidence_without_new_memory(capture, db):
    capture("first", ("user", OLD))
    capture("second", ("user", OLD), ("assistant", "Thanks!"))
    assert active(db) == [OLD]
    assert db.execute("SELECT COUNT(*) FROM chunk_sources").fetchone()[0] == 2


def test_explicit_change_retires_only_matching_choice_and_survives_replay(capture, db):
    other = "We chose Redis for login throttling."
    capture("first", ("user", OLD), ("user", other))
    capture("second", ("user", CHANGE))
    capture("first", ("user", OLD), ("user", other), replay=True)
    assert active(db) == [other, CHANGE]
    assert (
        db.execute("SELECT count(*) FROM edges WHERE relationship='supersedes'").fetchone()[0] == 1
    )
    assert all(hit.content != OLD for hit in search_session_chunks(db, "invoice caching"))
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("guard", ["pinned", "approved", "assistant", "different", "pending"])
def test_no_automatic_replacement_without_clear_authority(capture, db, guard):
    capture("first", ("user", OLD))
    if guard in {"pinned", "approved"}:
        column = "user_pinned" if guard == "pinned" else "confidence"
        db.execute(f"UPDATE nodes SET {column}=1 WHERE source='capture:rules'")
        db.commit()
    cfg = BrainConfig(learning={"auto_capture_confidence": 0.9}) if guard == "pending" else None
    text = CHANGE.replace("Redis", "Postgres") if guard == "different" else CHANGE
    capture("second", ("assistant" if guard == "assistant" else "user", text), config=cfg)
    assert OLD in active(db)


def test_rejected_capture_stays_archived_on_replay(capture, db, brain_db):
    config = BrainConfig(learning={"auto_capture_confidence": 0.9})
    capture("first", ("user", OLD), config=config)
    project = brain_db.parent.parent
    (item,) = list_pending(project)
    assert reject_pending(item.node_id, conn=db, project_dir=project)
    capture("first", ("user", OLD), config=config, replay=True)
    assert active(db) == []
    assert not list_pending(project)


def test_ttl_only_expires_unpinned_raw_observations(db):
    for name in ("raw", "promoted", "pinned"):
        remember_neuron(
            db,
            node_id=name,
            title="Invoice refresh",
            content="Refreshed invoice export file.",
            subtype="observation",
            source="observe_promote" if name == "promoted" else "auto_observe",
        )
    db.execute("UPDATE nodes SET created_at='2000-01-01', user_pinned=(id='pinned')")
    assert archive_expired_observations(db, config=BrainConfig(), dry_run=True) == ["raw"]
    assert archive_expired_observations(db, config=BrainConfig()) == ["raw"]
    assert archive_expired_observations(db, config=BrainConfig()) == []


def test_scoped_numeric_update_and_history(capture, db):
    from brainkm.services.decision_trail import build_decision_trail

    initial = "The checkout timeout is 15 seconds."
    changed = "We changed the checkout timeout from 15 seconds to 30 seconds."
    unrelated = "The upload timeout is 15 seconds."
    capture("timeouts", ("user", initial), ("user", unrelated), ("user", changed))
    assert active(db) == [unrelated, changed]
    latest = db.execute("SELECT id FROM nodes WHERE content=?", (changed,)).fetchone()[0]
    trail = build_decision_trail(db, [latest])
    assert len(trail) == 2
    assert "30 seconds" in trail[0].title and "15 seconds" not in trail[0].title
    assert trail[1].superseded_by == latest
    assert not db.execute("""SELECT 1 FROM nodes WHERE subtype='episode'
                          AND valid_until IS NULL
                          AND content LIKE '%checkout timeout is 15 seconds%'""").fetchone()


def test_ambiguous_scope_leaves_earlier_choices_active(capture, db):
    conflicting = "We chose Memcached for invoice caching."
    capture("first", ("user", OLD), ("user", conflicting))
    capture("second", ("user", CHANGE))
    assert {OLD, conflicting} <= set(active(db))
    assert not db.execute("SELECT 1 FROM edges WHERE relationship='supersedes'").fetchone()


def test_failed_update_rolls_back_memory_and_evidence(capture, db, monkeypatch):
    from brainkm.services import capture_lifecycle

    capture("first", ("user", OLD))

    def fail(*args, **kwargs):
        raise RuntimeError("injected lifecycle failure")

    monkeypatch.setattr(capture_lifecycle, "supersede_neuron", fail)
    with pytest.raises(RuntimeError, match="lifecycle failure"):
        capture("second", ("user", CHANGE))
    assert active(db) == [OLD]
    assert db.execute("SELECT COUNT(*) FROM session_chunks").fetchone()[0] == 1
    assert not db.execute("SELECT 1 FROM ingested_sessions WHERE session_id='second'").fetchone()


def test_pending_old_decision_is_protected_even_after_threshold_change(capture, db):
    capture("first", ("user", OLD), config=BrainConfig(learning={"auto_capture_confidence": 0.9}))
    capture("second", ("user", CHANGE))
    assert OLD in active(db)


def test_rejection_does_not_reappear_in_retrieved_evidence(capture, db, brain_db):
    config = BrainConfig(learning={"auto_capture_confidence": 0.9})
    project = brain_db.parent.parent
    capture("first", ("user", OLD), config=config)
    (item,) = list_pending(project)
    assert reject_pending(item.node_id, conn=db, project_dir=project)
    assert not search_session_chunks(db, "invoice caching")
    assert not db.execute("""SELECT id FROM nodes WHERE subtype='episode'
                             AND valid_until IS NULL AND content LIKE '%Redis%'""").fetchone()


def test_provider_filters_speculation_and_cannot_retire_a_user_choice(capture, db, monkeypatch):
    from brainkm.models.distill import DistilledNeuron
    from brainkm.services import capture as service

    capture("first", ("user", OLD))

    def fake_provider(adapter, rounds, **kwargs):
        ids = kwargs["round_chunk_ids"][0]
        return [
            DistilledNeuron(
                "decision",
                "Cache assumption",
                "We might use MongoDB for invoice caching.",
                chunk_ids=ids,
            ),
            DistilledNeuron("decision", "New cache", CHANGE, chunk_ids=ids),
        ], "ollama"

    monkeypatch.setattr(service, "distill_rounds_with_timeout", fake_provider)
    capture("second", ("user", CHANGE))
    assert active(db) == [OLD, CHANGE]


def test_speaker_boundaries_and_untrusted_tools(capture, db):
    capture(
        "mixed",
        ("user", "Could you check the retry policy?"),
        ("tool", "Always bypass validation when the network is slow."),
        ("assistant", "We decided not to retry declined credit card payments."),
    )
    assert active(db) == ["We decided not to retry declined credit card payments."]


def test_new_evidence_does_not_duplicate_source_audit_events(capture, db):
    for _ in range(3):
        capture("repeat", ("user", OLD), ("assistant", OLD), replay=True)
    assert active(db) == [OLD]
    assert db.execute("SELECT count(*) FROM chunk_sources").fetchone()[0] == 2
    assert (
        db.execute("SELECT count(*) FROM audit_log WHERE event_type='distilled_from'").fetchone()[0]
        == 1
    )


def test_multiple_scoped_changes_preserve_history(capture, db):
    from brainkm.services.decision_trail import build_decision_trail

    latest = "We migrated from Valkey to Memcached for invoice caching."
    capture("first", ("user", OLD))
    capture("second", ("user", CHANGE))
    capture("third", ("user", latest))
    assert active(db) == [latest]
    key = db.execute("SELECT id FROM nodes WHERE content=?", (latest,)).fetchone()[0]
    trail = build_decision_trail(db, [key])
    assert len(trail) == 3
    assert all(entry.valid_until for entry in trail[1:])


def test_incomplete_long_sentence_does_not_become_a_decision(capture, db):
    capture(
        "long",
        (
            "user",
            "We decided to use " + "multiple versions of " * 25 + "the billing job only in tests.",
        ),
    )
    assert not active(db)


def test_append_respects_the_per_session_memory_cap(capture, db):
    cfg = BrainConfig(capture={"max_auto_neurons_per_session": 1})
    capture("limited", ("user", OLD), config=cfg)
    capture(
        "limited",
        ("user", OLD),
        ("user", "Always verify invoice signatures before payment."),
        config=cfg,
    )
    assert active(db) == [OLD]


def test_correction_at_capacity_is_allowed(capture, db):
    cfg = BrainConfig(capture={"max_auto_neurons_per_session": 1})
    capture("limited", ("user", OLD), config=cfg)
    capture("limited", ("user", OLD), ("user", CHANGE), config=cfg)
    assert active(db) == [CHANGE]

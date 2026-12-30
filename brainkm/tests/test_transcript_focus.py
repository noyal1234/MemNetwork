"""Evidence selection for conversations, independent of benchmark fixtures."""

import pytest

from brainkm.services.budget import BudgetLine
from brainkm.services.retrieval.pack_precision import focus_transcripts

QUERY = "Where did I rent the tandem bicycle for the riverside festival?"
FIRST = "[user] I rented a tandem bicycle for the riverside festival.\n[assistant] Enjoy!"


def select(other, *, leader=FIRST, score=0.6, query=QUERY, protected=False):
    # Identical opening summaries make it important to check the full bodies.
    lines = [
        BudgetLine(key, "memory", "context", "Trip", "Weekend", 8, 3, weight)
        for key, weight in (("first", 1.0), ("other", score))
    ]
    result = focus_transcripts(
        lines,
        query,
        {"first": leader, "other": other},
        protected={"other"} if protected else set(),
    )
    return [line.node_id for line in result]


def test_discards_weak_assistant_suggestion_but_keeps_requested_session():
    suggestion = "USER: What should I do tomorrow?\nASSISTANT: Rent a tandem bicycle."
    assert select(suggestion) == ["first"]
    assert select(suggestion, protected=True) == ["first", "other"]
    assert select(suggestion, score=0.92) == ["first", "other"]


def test_user_evidence_accumulates_across_turns():
    other = "User: A tandem.\nAssistant: What kind?\nUser: A bicycle from the pier."
    assert select(other, score=0.3) == ["first", "other"]


@pytest.mark.parametrize(
    "body",
    [
        "Unstructured meeting notes about the festival.",
        "User: Did we rent a bike?",
        "Assistant: You could visit a festival.",
    ],
)
def test_ambiguous_speaker_boundaries_leave_matches_alone(body):
    assert select(body) == ["first", "other"]
    assert select(FIRST, leader=body) == ["first", "other"]


def test_tool_output_does_not_count_as_user_evidence():
    other = "[user] Directions?\n[tool] tandem bicycle riverside festival\n[assistant] Turn left."
    assert select(other) == ["first"]
    assert select(other, query="Which festival?") == ["first", "other"]


def test_session_recall_counts_missing_secondary_evidence(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from brainkm.bench import longmemeval_bench as bench

    dataset = tmp_path / "sessions.json"
    dataset.write_text(
        json.dumps(
            [
                {
                    "question_id": "trip",
                    "question_type": "multi-session",
                    "question": QUERY,
                    "answer_session_ids": ["pier", "rental"],
                    "haystack_session_ids": ["pier", "rental"],
                    "haystack_sessions": [
                        [{"role": "user", "content": body}]
                        for body in ("At the pier.", "Tandem bicycle.")
                    ],
                }
            ]
        )
    )
    manifest = SimpleNamespace(included_ids=["pier", "pier"], tokens_used=35)
    monkeypatch.setattr(
        bench, "compile_context_pack", lambda *a, **kw: SimpleNamespace(truncation=manifest)
    )
    result = bench.run_longmemeval_suite(dataset=dataset, stratify=0)
    metrics = {c.name: c.detail for c in result.cases}
    assert metrics["aggregate/recall_at_budget"].startswith("1.000")
    assert metrics["aggregate/pack_session_recall"] == "0.500 (1/2)"
    assert "session_recall=0.500 (1/2)" in bench.format_longmemeval_summary(result)

from brainkm.bench.bench_db import ensure_fixture_neuron
from brainkm.db.connection import connect
from brainkm.services.retrieval.activation import _ActivationMeta
from brainkm.services.retrieval.pack_render import _summarize_memory_content
from brainkm.services.search import rank_activated_nodes


def test_answer_beats_problem_report_only_for_solution_questions(brain_db):
    conn = connect(brain_db)
    try:
        ensure_fixture_neuron(
            conn,
            node_id="issue",
            title="Duplicate invoice delivery",
            content="Incident: duplicate invoice delivery during retries.",
        )
        ensure_fixture_neuron(
            conn,
            node_id="answer",
            title="Deduplication",
            content="Use the invoice ID as the idempotency key.",
        )
        hits = {"issue": _ActivationMeta(1, 0), "answer": _ActivationMeta(0.75, 0)}

        def first(query):
            ranked = rank_activated_nodes(conn, hits, query=query, direct_match_ids=frozenset(hits))
            return ranked[0].node_id

        assert first("How do we prevent duplicate invoice delivery?") == "answer"
        assert first("Duplicate invoice delivery") == "issue"
        assert first("What incident caused duplicate invoice delivery?") == "issue"
    finally:
        conn.close()


def test_summary_includes_later_evidence_without_replacing_policy():
    body = "Archive settings.\nNightly jobs only. Invoice retention is 90 days."
    assert "90 days" in _summarize_memory_content(body, "fact", query="invoice retention")
    assert _summarize_memory_content(body, "fact", query="invoice timeout") == "Archive settings."
    rule = body + "\nAlways redact logs."
    assert _summarize_memory_content(rule, "rule", query="invoice retention") == rule


def test_first_pack_answers_without_followup(brain_db):
    from brainkm.bench.evidence import retrieved_text
    from brainkm.models.brain_config import BrainConfig
    from brainkm.models.schemas import ContextPackRequest
    from brainkm.tools.dispatch import handle_context_pack

    tasks = [
        (
            "invoice retention",
            "Scheduled exports run nightly.\nInvoice retention is 90 days.",
            "90 days",
        ),
        ("session expiry", "Authentication settings.\nSession expiry is 15 minutes.", "15 minutes"),
        (
            "backup location",
            "Operations handbook.\nBackup location is the Dublin region.",
            "Dublin",
        ),
        ("retry delay", "Retry delay is 30 seconds.\nSee the operations handbook.", "30 seconds"),
        (
            "worker concurrency",
            "Workers share one pool.\nWorker concurrency defaults to eight.",
            "eight",
        ),
    ]
    conn = connect(brain_db)
    try:
        # Give rare query terms enough contrast for default BM25 abstention.
        for i in range(60):
            ensure_fixture_neuron(
                conn,
                node_id=f"other-{i}",
                title=f"Unrelated export job {i}",
                content="Daily jobs write metrics to the monitoring service.",
            )
        for i, (_, body, _) in enumerate(tasks):
            ensure_fixture_neuron(
                conn, node_id=f"note-{i}", title=f"Operating notes {i}", content=body
            )
        conn.commit()
        for query, _, answer in tasks:
            pack = handle_context_pack(
                conn,
                ContextPackRequest(query=query),
                config=BrainConfig(),
                project_dir=brain_db.parent.parent,
            )
            assert answer in retrieved_text(pack), query
            assert pack.truncation.tokens_used <= 1500
    finally:
        conn.close()


def test_capture_benchmark_uses_isolated_project(tmp_path):
    from brainkm.bench.bench_runner import run_bench_suite

    db = tmp_path / "brain.db"
    result = run_bench_suite("capture", db)
    assert not db.exists()
    assert result.passed == result.total, result.cases
    assert {"precision", "recall", "f1", "proposal", "negative_decision"} <= {
        case.name for case in result.cases
    }


def test_capture_benchmark_counts_wrong_subtypes_as_extra_and_missing(tmp_path, monkeypatch):
    from brainkm.bench import capture_bench

    monkeypatch.setattr(
        capture_bench,
        "_SESSIONS",
        {
            "mismatch": [
                ("user", "We chose opaque handles instead of cookies for mobile login.", "rule")
            ]
        },
    )
    result = capture_bench.run_capture_suite(tmp_path / "db")
    assert result.passed == 0
    assert "tp=0 fp=1 fn=1" in result.cases[0].detail


def test_function_question_prefers_function_over_file(brain_db):
    conn = connect(brain_db)
    try:
        for subtype in ("file", "function"):
            ensure_fixture_neuron(
                conn, node_id=subtype, title=f"Invoice {subtype}", kind="code", subtype=subtype
            )
        hits = {"file": _ActivationMeta(1, 0), "function": _ActivationMeta(0.75, 1)}
        assert rank_activated_nodes(conn, hits)[0].node_id == "file"
        ranked = rank_activated_nodes(conn, hits, query="Which function signs invoices?")
        assert ranked[0].node_id == "function"
    finally:
        conn.close()

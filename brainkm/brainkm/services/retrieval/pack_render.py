"""Pack render for context pack."""

from __future__ import annotations

import re
import sqlite3

from brainkm.models.schemas import NeuronResult
from brainkm.services.budget import (
    BudgetLine,
    line_tokens,
    priority_for,
    render_pack_section,
)
from brainkm.services.memory import token_count
from brainkm.services.retrieval.pack_precision import topic_terms

MAX_QUERY_CHARS = 240
MAX_PACK_QUERY_TOKENS = 40


def _to_budget_line(row: sqlite3.Row) -> BudgetLine:
    content = _display_content(row)
    return BudgetLine(
        node_id=row["id"],
        kind=row["kind"],
        subtype=row["subtype"],
        title=row["title"],
        content=content,
        tokens=line_tokens(row["title"], content),
        priority=priority_for(row["kind"], row["subtype"]),
    )


def _display_content(row: sqlite3.Row) -> str:
    """Format node content for packs — code nodes include path + location, not AST JSON."""
    raw = (row["content"] or "").strip()
    path = ""
    try:
        path = (row["path"] or "").strip()
    except (IndexError, KeyError):
        path = ""
    if row["kind"] != "code":
        return raw
    # Drop trailing Graphify extra JSON (`L54 | {"_origin": "ast"}`).
    location = raw.split(" | ", 1)[0].strip() if raw else ""
    if location.startswith("{"):
        location = ""
    parts = [p for p in (path, location) if p]
    return " — ".join(parts) if parts else raw


_POLICY_MARKERS = (
    "remember_neuron",
    "redact",
    "redaction",
    "supersede",
    "WriteQueue",
    "sanitize",
)


def _cached_compress(
    conn: sqlite3.Connection | None,
    *,
    neuron_id: str | None,
    body: str,
    engine_version: str,
    intensity: str,
    ttl_seconds: float | None = None,
) -> str | None:
    if conn is None or neuron_id is None:
        return None
    from brainkm.services.compression.dual_store import get_compressed_view

    try:
        return get_compressed_view(
            conn,
            neuron_id=neuron_id,
            full_body=body,
            engine_version=engine_version,
            intensity=intensity,
            ttl_seconds=ttl_seconds,
        )
    except sqlite3.Error:
        return None


def _store_compressed(
    conn: sqlite3.Connection | None,
    *,
    neuron_id: str | None,
    body: str,
    compressed_text: str,
    engine_version: str,
    intensity: str,
) -> None:
    if conn is None or neuron_id is None or not compressed_text.strip():
        return
    from brainkm.services.compression.dual_store import put_compressed_view

    try:
        put_compressed_view(
            conn,
            neuron_id=neuron_id,
            full_body=body,
            compressed_text=compressed_text,
            engine_version=engine_version,
            intensity=intensity,
        )
    except sqlite3.Error:
        pass


def _summarize_memory_content(
    content: str,
    subtype: str | None,
    *,
    decision_egress_lossy: bool = False,
    decision_egress_min_pct: float = 95.0,
    conn: sqlite3.Connection | None = None,
    neuron_id: str | None = None,
    query: str = "",
    cache_ttl_seconds: float | None = None,
) -> str:
    """Summary-first with policy markers preserved for rule/decision neurons.

    Optional lite prose on decision/rule egress only when polarity rubric passes.
    Compressed text is cached per (neuron_id, body_hash, engine_version, intensity)
    via the dual-store so repeat egress of the same neuron skips recompression.
    """
    body = content.strip()
    if not body:
        return body
    if subtype in {"rule", "decision"} and token_count(body) <= 80:
        return body
    if subtype in {"rule", "decision"} and decision_egress_lossy:
        from brainkm.services.compression.intent_dial import prose_intensity_for_query
        from brainkm.services.compression.pipeline import ENGINE_VERSION, compress_text
        from brainkm.services.compression.polarity import meets_answerability_bar

        # subtype=None bypasses intent_dial's decision/rule hard-off — the caller
        # has already opted into lossy egress; the dial only picks lite vs full.
        intensity = prose_intensity_for_query(query, subtype=None, default="lite")

        candidate = _cached_compress(
            conn,
            neuron_id=neuron_id,
            body=body,
            engine_version=ENGINE_VERSION,
            intensity=intensity,
            ttl_seconds=cache_ttl_seconds,
        )
        if candidate is None:
            result = compress_text(
                body,
                kind="memory",
                subtype=subtype,
                prose_intensity=intensity,
                allow_decision_lossy=True,
            )
            candidate = result.text
            _store_compressed(
                conn,
                neuron_id=neuron_id,
                body=body,
                compressed_text=candidate,
                engine_version=ENGINE_VERSION,
                intensity=intensity,
            )
        if meets_answerability_bar(
            body,
            candidate,
            min_pct=decision_egress_min_pct,
        ):
            return candidate
    first_line = body.split("\n", 1)[0].strip()
    if len(first_line) > 160:
        first_line = first_line[:157] + "…"
    lower_body = body.lower()
    lower_first = first_line.lower()
    for marker in _POLICY_MARKERS:
        marker_lower = marker.lower()
        if marker_lower in lower_body and marker_lower not in lower_first:
            idx = lower_body.find(marker_lower)
            start = body.rfind(".", 0, idx) + 1
            end = body.find(".", idx + len(marker))
            clause = body[start : end if end > 0 else len(body)].strip()
            if clause:
                return f"{first_line} — {clause}"
    # Keep the opening context and one complete, more specific sentence.
    # Avoid extracting isolated clauses from policy and decision text.
    if query and subtype in {"fact", "context", "error"} and body != first_line:
        terms = topic_terms(query)
        best = max(1, len(terms & topic_terms(first_line)))
        evidence = ""
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", body):
            if len(sentence) > 160 or sentence in first_line:
                continue
            overlap = len(terms & topic_terms(sentence))
            if overlap > best:
                best, evidence = overlap, sentence
        if evidence:
            return f"{first_line} — {evidence}"
    return first_line


def _to_neuron_result(row: sqlite3.Row, *, score: float | None = None) -> NeuronResult:
    path = None
    try:
        path = row["path"]
    except (IndexError, KeyError):
        path = None
    return NeuronResult(
        node_id=row["id"],
        kind=row["kind"],
        subtype=row["subtype"],
        title=row["title"],
        content=_display_content(row),
        score=score,
        path=path,
    )


def _cap_query_for_pack(query: str) -> str:
    text = query.strip()
    if len(text) > MAX_QUERY_CHARS:
        text = text[: MAX_QUERY_CHARS - 1].rstrip() + "…"
    # Ensure the echoed query itself stays small in tokens.
    while text and token_count(text) > MAX_PACK_QUERY_TOKENS:
        text = text[: max(0, len(text) - 20)].rstrip() + "…"
    return text


def _fit_pack_text(
    *,
    query_echo: str,
    pre_sections: list[str],
    neuron_kept: list[BudgetLine],
    graph_kept: list[BudgetLine],
    proc_kept: list[BudgetLine],
    omitted_ids: list[str],
    total_tokens: int,
    prefer_procedures: bool = False,
) -> tuple[str, list[BudgetLine], list[BudgetLine], list[BudgetLine]]:
    """Assemble pack_text and drop lowest-priority lines until it fits total_tokens."""
    neurons = list(neuron_kept)
    graphs = list(graph_kept)
    procs = list(proc_kept)

    def build(omit_footer: bool = False) -> str:
        parts = ["# Context pack", "", f"Query: {query_echo}", ""]
        parts.extend(pre_sections)
        parts.extend(render_pack_section("Decisions & facts", neurons))
        parts.extend(render_pack_section("Code neighborhood", graphs))
        parts.extend(render_pack_section("Procedures", procs))
        if omitted_ids and not omit_footer:
            parts.extend(
                [
                    "## Truncated / expand",
                    "",
                    f"Omitted {len(omitted_ids)} nodes (token cap). "
                    "Expand a listed id via `recall` with `truncation_followup: true` "
                    "(summary-first packs use gists — expand before re-reading source).",
                    "",
                ]
            )
        return "\n".join(parts).rstrip() + "\n"

    pack_text = build()
    if token_count(pack_text) <= total_tokens:
        return pack_text, neurons, graphs, procs

    # Drop from the end of lowest-priority channel lists until under budget.
    # Procedure-intent: shed memories first so tool chains survive.
    pools = [neurons, graphs, procs] if prefer_procedures else [procs, graphs, neurons]
    while any(pools) and token_count(pack_text) > total_tokens:
        for pool in pools:
            if pool:
                pool.pop()
                break
        pack_text = build()

    if token_count(pack_text) > total_tokens:
        pack_text = build(omit_footer=True)
    # Hard clip as last resort (should be rare).
    while token_count(pack_text) > total_tokens and len(pack_text) > 80:
        pack_text = pack_text[: int(len(pack_text) * 0.9)].rstrip() + "\n…"
    return pack_text, neurons, graphs, procs

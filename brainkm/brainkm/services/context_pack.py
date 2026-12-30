"""Task-specific context pack compiler — live DB, token-budgeted."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path

from brainkm.models.brain_config import BrainConfig
from brainkm.models.schemas import ContextPackResponse, NeuronResult
from brainkm.services.budget import (
    MCP_JSON_OVERHEAD_TOKENS,
    PACK_FRAMING_OVERHEAD_TOKENS,
    BudgetLine,
    context_pack_slots,
    line_tokens,
    pack_priority_for,
    pre_tool_pack_slots,
    truncate_by_channels,
)
from brainkm.services.channel_health import graph_available
from brainkm.services.confidence import Confidence, confidence_for_top_result
from brainkm.services.memory import token_count
from brainkm.services.outbound import filter_outbound_text
from brainkm.services.retrieval import dialogue
from brainkm.services.retrieval.pack_graph import (
    _MAX_SEEDS,
    _collect_graph_neighborhood,
    _memories_about_seeds,
    _resolve_graph_seeds,
    _resolve_seed_ref_ids,
    indexed_symbol_match,
)
from brainkm.services.retrieval.pack_graph import resolve_pack_code_ref as resolve_pack_code_ref
from brainkm.services.retrieval.pack_precision import focus_memories, focus_transcripts
from brainkm.services.retrieval.pack_render import MAX_PACK_QUERY_TOKENS as MAX_PACK_QUERY_TOKENS
from brainkm.services.retrieval.pack_render import MAX_QUERY_CHARS as MAX_QUERY_CHARS
from brainkm.services.retrieval.pack_render import (
    _cap_query_for_pack,
    _fit_pack_text,
    _summarize_memory_content,
)
from brainkm.services.retrieval.procedures import _is_procedure_intent, _select_procedures_for_pack
from brainkm.services.retrieval.relevance import QueryEvidence
from brainkm.services.retrieval.seeds import (
    _PATH_RE,
    _project_relative_seed,
    _query_has_strong_seed,
)
from brainkm.services.retrieval.seeds import derive_pre_tool_query as derive_pre_tool_query
from brainkm.services.retrieval.seeds import extract_seed_candidates as extract_seed_candidates
from brainkm.services.retrieval.seeds import path_stem_tokens as path_stem_tokens
from brainkm.services.search import (
    count_token_overlap,
    query_tokens,
    recall_with_bfs,
)

GRAPH_HINT = (
    "Graph available but no symbol/path resolved from query — "
    "retry with a symbol/path in the query or seed_refs. "
    "For pure call/import/blast-radius questions prefer traverse. "
    "Stale graphs auto-queue a refresh; or run `brainkm graph sync`."
)
_SEED_ABOUT_BOOST = 1.75
_PACK_MEMORY_CAPS: dict[str, int] = {
    "error": 1,
    "episode": 1,
    "observation": 1,
}
# decision/rule/fact and any other memory subtype: uncapped (explicit default)


def _apply_memory_subtype_caps(
    lines: list[BudgetLine],
    *,
    debug: bool,
) -> list[BudgetLine]:
    """Keep top-N by score within capped subtypes; other subtypes uncapped."""
    caps = dict(_PACK_MEMORY_CAPS)
    if debug:
        caps["error"] = 2
    # Sort by score desc, then priority asc.
    ordered = sorted(lines, key=lambda line: (-line.score, line.priority, line.node_id))
    kept: list[BudgetLine] = []
    counts: dict[str, int] = {}
    for line in ordered:
        subtype = line.subtype or ""
        cap = caps.get(subtype)
        if cap is not None:
            used = counts.get(subtype, 0)
            if used >= cap:
                continue
            counts[subtype] = used + 1
        kept.append(line)
    return kept


def compile_context_pack(
    conn: sqlite3.Connection,
    query: str,
    *,
    config: BrainConfig,
    project_dir: Path | None = None,
    seed_refs: list[str] | None = None,
    slots: dict[str, int] | None = None,
    include_structured: bool = False,
    summary_first: bool | None = None,
    extra_seed_ids: list[str] | None = None,
    include_sources: bool | None = None,
    session_id: str | None = None,
    track_injection: bool = True,
) -> ContextPackResponse:
    """Compile a bounded task pack from live brain.db."""
    from brainkm.models.schemas import ProvenanceSource
    from brainkm.services.budget import adaptive_token_budget
    from brainkm.services.compress import dedup_budget_lines, mmr_diversify
    from brainkm.services.feedback import record_injected
    from brainkm.services.provenance import compact_sources_for_node

    use_summary = config.compression.summary_first if summary_first is None else summary_first
    effective_slots = slots or context_pack_slots(config, query)
    if slots is None and _is_procedure_intent(query):
        # Steal from neurons so tool-chain answers survive the hard cap.
        boosted = dict(effective_slots)
        steal = min(280, max(0, boosted.get("neurons", 0) // 2))
        if steal:
            boosted["neurons"] = max(0, boosted.get("neurons", 0) - steal)
            boosted["procedures"] = boosted.get("procedures", 0) + steal
        effective_slots = boosted
    budget_cap = adaptive_token_budget(config, query)
    # Always respect budget_cap; custom slots must not widen the truncate pass.
    hard_cap = max(
        0,
        min(budget_cap, sum(effective_slots.values())) - PACK_FRAMING_OVERHEAD_TOKENS,
    )
    graph_ok = graph_available(conn)
    query_echo = _cap_query_for_pack(query)

    from brainkm.services.intent import QueryIntent, route_query

    routing = route_query(query)
    debug_intent = routing.intent == QueryIntent.DEBUG

    # Resolve seed_refs once (silently drop misses); bias memory + graph + procedures.
    resolved_seed_ids = _resolve_seed_ref_ids(conn, seed_refs)
    merged_extra = list(dict.fromkeys([*(extra_seed_ids or []), *resolved_seed_ids]))
    about_boost_ids = _memories_about_seeds(conn, resolved_seed_ids)

    opening = (
        config.recall.hybrid_history
        and use_summary
        and not merged_extra
        and not debug_intent
        and not config.semantic_enabled()
        and dialogue.prefer_opening(conn, query)
    )
    while True:
        neuron_lines: list[BudgetLine] = []

        recall = recall_with_bfs(
            conn,
            query,
            graph=config.graph,
            opening=opening,
            recall=config.recall,
            semantic=config.semantic_config(),
            project_dir=project_dir,
            extra_seed_ids=merged_extra or None,
        )
        evidence = QueryEvidence.parse(query)
        transcripts: dict[str, str] = {}
        code_seed_refs = [node.node_id for node in recall.nodes if node.kind == "code"]
        for ranked in recall.nodes:
            if ranked.kind != "memory":
                continue
            raw = ranked.content
            if ranked.subtype == "context" and raw and use_summary:
                raw = dialogue.normalize_turns(raw)
            cleaned = filter_outbound_text(ranked.title or "", raw, require_noise_gate=True)
            if cleaned is None:
                continue
            content = cleaned.content or None
            if opening and content:
                content = content[: dialogue.OPENING_CHARS]
            if ranked.subtype == "context" and content:
                transcripts[ranked.node_id] = content
            if use_summary and content:
                content = _summarize_memory_content(
                    content,
                    ranked.subtype,
                    decision_egress_lossy=config.compression.decision_egress_lossy,
                    decision_egress_min_pct=config.compression.decision_egress_min_pct,
                    conn=conn,
                    neuron_id=ranked.node_id,
                    query=query,
                    cache_ttl_seconds=config.compression.cache_ttl_seconds,
                )
            score = float(ranked.score)
            if ranked.node_id in about_boost_ids:
                score *= _SEED_ABOUT_BOOST
            neuron_lines.append(
                BudgetLine(
                    node_id=ranked.node_id,
                    kind=ranked.kind,
                    subtype=ranked.subtype,
                    title=cleaned.title,
                    content=content,
                    tokens=line_tokens(cleaned.title, content),
                    priority=min(
                        pack_priority_for(ranked.kind, ranked.subtype, debug=debug_intent),
                        4,
                    ),
                    score=score,
                )
            )

        # Soft-boost before subtype caps (score-sorted top-N within capped subtypes).
        neuron_lines = _apply_memory_subtype_caps(neuron_lines, debug=debug_intent)

        protected = about_boost_ids.union(merged_extra)
        explicit = protected.copy()
        protected.update(dialogue.direct_accounts(transcripts, query))
        if not debug_intent:
            protected.update(dialogue.specific_accounts(transcripts, query))
        neuron_lines = focus_memories(neuron_lines, query, protected=protected)
        if len(transcripts) > 1:
            neuron_lines = focus_transcripts(neuron_lines, query, transcripts, protected=protected)
        if transcripts and not debug_intent:
            neuron_lines = dialogue.select(neuron_lines, transcripts, query, protected)
            neuron_lines = dialogue.refine(neuron_lines, transcripts, query, explicit)
        if use_summary and transcripts:
            for i, line in enumerate(neuron_lines):
                if line.node_id in transcripts:
                    passage = dialogue.excerpt(transcripts[line.node_id], query)
                    if passage:
                        neuron_lines[i] = replace(
                            line, content=passage, tokens=line_tokens(line.title, passage)
                        )
        if neuron_lines or not opening:
            break
        opening = False
    # Keep the strongest answer first through subtype sorting, MMR and
    # truncation. Resolve ties with the original subtype ordering.
    if neuron_lines:
        neuron_lines[0] = replace(neuron_lines[0], priority=0)
    if config.compression.pack_dedup:
        neuron_lines = dedup_budget_lines(
            neuron_lines,
            use_embeddings=config.semantic_enabled(),
            prefer_score=True,
        )
    if config.compression.pack_diversity:
        neuron_lines = mmr_diversify(neuron_lines)
    if config.compression.session_dedup and session_id:
        from brainkm.services.compression.session_dedup import filter_already_injected

        neuron_lines, _suppressed = filter_already_injected(
            neuron_lines,
            conn=conn,
            session_id=session_id,
        )

    graph_lines: list[BudgetLine] = []
    graph_results: list[NeuronResult] = []
    graph_hint: str | None = None
    if graph_ok:
        merged_refs = list(seed_refs or []) + code_seed_refs
        seed_ids = _resolve_graph_seeds(
            conn,
            query,
            explicit=merged_refs or None,
        )
        # Prefer explicitly resolved pack seeds when present.
        for sid in resolved_seed_ids:
            if sid not in seed_ids:
                seed_ids = [sid, *seed_ids][:_MAX_SEEDS]
        if seed_ids:
            graph_lines, graph_results = _collect_graph_neighborhood(
                conn,
                seed_ids,
                config=config,
                query=query,
                seed_refs=seed_refs,
            )
        else:
            graph_hint = GRAPH_HINT

    elif evidence.code_types and not recall.abstained:
        graph_lines, graph_results = indexed_symbol_match(recall, evidence.code_types)

    proc_lines = _select_procedures_for_pack(
        conn,
        query,
        seed_refs=seed_refs,
        seed_ids=resolved_seed_ids,
        ranked_ids=tuple(n.node_id for n in recall.nodes if n.kind == "procedure"),
    )

    pack_abstained = _should_abstain_pack(
        query=query,
        seed_refs=seed_refs,
        recall_abstained=bool(getattr(recall, "abstained", False)),
        neuron_lines=neuron_lines,
        graph_lines=graph_lines,
    )
    if pack_abstained:
        had_noise = bool(graph_lines or proc_lines)
        graph_lines = []
        graph_results = []
        proc_lines = []
        if graph_ok and had_noise:
            graph_hint = (
                "Low-confidence pack — no path/symbol seed and recall abstained; "
                "retry with a file path or symbol (or use recall/traverse)."
            )

    # Suppress a reported symptom only when the pack contains an answer.
    # Keep facts, explicit seeds and debugging evidence even for named recipes.
    symbols = {line.title.casefold() for line in graph_lines if line.subtype in evidence.code_types}
    answered = (
        symbols
        or (evidence.steps and proc_lines)
        or any(line.subtype in {"decision", "rule"} for line in neuron_lines)
    )
    if answered and not debug_intent:
        neuron_lines = [
            line
            for line in neuron_lines
            if line.node_id in about_boost_ids
            or line.node_id in merged_extra
            or (
                not evidence.unresolved(line.subtype, line.content or "")
                and (
                    not symbols
                    or line.subtype not in {"fact", "context"}
                    or any(name in f"{line.title} {line.content}".casefold() for name in symbols)
                )
            )
        ]

    channels = {
        "neurons": neuron_lines,
        "graph": graph_lines,
        "procedures": proc_lines,
    }
    included, manifest = truncate_by_channels(
        channels,
        effective_slots,
        dynamic_reallocation=config.budget.dynamic_reallocation,
        hard_cap=hard_cap,
    )
    included_by_id = {line.node_id: line for line in included}
    included_ids = set(included_by_id)

    # Prefer truncated content from the budget pass.
    neuron_kept = [
        included_by_id[line.node_id] for line in neuron_lines if line.node_id in included_ids
    ]
    graph_kept = [
        included_by_id[line.node_id] for line in graph_lines if line.node_id in included_ids
    ]
    proc_kept = [
        included_by_id[line.node_id] for line in proc_lines if line.node_id in included_ids
    ]
    graph_results = [node for node in graph_results if node.node_id in included_ids]

    pre_sections: list[str] = []
    if not graph_ok:
        message = "indexed symbol only" if graph_lines else "FTS-only neighborhood"
        pre_sections.extend([f"> Graph unavailable — {message}.", ""])
    elif graph_hint:
        pre_sections.extend([f"> {graph_hint}", ""])

    # Compact decision history (supersede chains) when query looks decision-shaped.
    from brainkm.services.decision_trail import (
        build_decision_trail,
        format_decision_history_section,
        should_include_history,
    )

    if should_include_history(
        include_history=None,
        intent=getattr(recall, "intent", None),
        query=query,
    ):
        decision_ids = [
            line.node_id
            for line in neuron_lines
            if (line.subtype or "") in {"decision", "rule", "fact"}
        ][:3]
        trail = build_decision_trail(conn, decision_ids, max_entries=8)
        history_lines = format_decision_history_section(trail)
        if history_lines:
            pre_sections.extend(history_lines)

    pack_text, neuron_kept, graph_kept, proc_kept = _fit_pack_text(
        query_echo=query_echo,
        pre_sections=pre_sections,
        neuron_kept=neuron_kept,
        graph_kept=graph_kept,
        proc_kept=proc_kept,
        omitted_ids=manifest.omitted_ids,
        total_tokens=max(
            100,
            budget_cap - MCP_JSON_OVERHEAD_TOKENS,
        ),
        prefer_procedures=_is_procedure_intent(query),
    )
    final_ids = {line.node_id for line in neuron_kept + graph_kept + proc_kept}
    if session_id and track_injection:
        try:
            record_injected(
                conn,
                [line.node_id for line in neuron_kept],
                session_id=session_id,
            )
        except Exception:  # noqa: BLE001
            pass
    dropped = [nid for nid in manifest.included_ids if nid not in final_ids]
    if dropped:
        manifest = manifest.model_copy(
            update={
                "included_ids": [nid for nid in manifest.included_ids if nid in final_ids],
                "omitted_ids": list(manifest.omitted_ids) + dropped,
                "tokens_used": token_count(pack_text),
            }
        )
    else:
        manifest = manifest.model_copy(update={"tokens_used": token_count(pack_text)})

    neurons: list[NeuronResult] = []
    if include_structured:
        from brainkm.services.mcp_results import trim_neurons_to_budget

        neurons = [
            NeuronResult(
                node_id=line.node_id,
                kind=line.kind,
                subtype=line.subtype,
                title=line.title,
                content=line.content,
            )
            for line in neuron_kept
        ]
        graph_results = [node for node in graph_results if node.node_id in final_ids]
        # Joint cap: structured arrays share the remainder after pack_text.
        # Reuse the same token_count path as TruncationManifest (not a second
        # estimator) so pack_text and structured cannot drift.
        pack_used = int(manifest.tokens_used) or token_count(pack_text)
        structured_budget = max(
            0,
            budget_cap - MCP_JSON_OVERHEAD_TOKENS - pack_used,
        )
        # Tiny remainder: drop whole structured arrays (no partial JSON items).
        # Split policy: 50/50 neurons then graph_nodes; each channel uses
        # trim_neurons_to_budget (keep whole items until last may truncate body).
        if structured_budget < 50:
            neurons = []
            graph_results = []
        else:
            half = max(25, structured_budget // 2)
            neurons = trim_neurons_to_budget(neurons, budget=half)
            graph_results = trim_neurons_to_budget(graph_results, budget=structured_budget - half)
    else:
        graph_results = []
        # Keep truncation id lists short so the MCP JSON envelope stays budgeted.
        manifest = manifest.model_copy(
            update={
                "included_ids": list(manifest.included_ids)[:25],
                "omitted_ids": list(manifest.omitted_ids)[:15],
            }
        )

    sources: dict[str, list[ProvenanceSource]] = {}
    want_sources = include_sources if include_sources is not None else config.recall.include_sources
    if want_sources:
        for line in neuron_kept[:8]:
            compact = compact_sources_for_node(conn, line.node_id, max_links=3)
            if compact:
                sources[line.node_id] = [ProvenanceSource(**item) for item in compact]

    confidence = _pack_retrieval_confidence(
        memory_kept=neuron_kept,
        graph_kept=graph_kept,
        fts_bm25_by_id=getattr(recall, "fts_bm25_by_id", {}) or {},
        min_bm25_strength=config.recall.min_bm25_strength,
        explicit_seed_refs=bool(seed_refs),
        strong_query_seed=_query_has_strong_seed(query),
        abstained=bool(getattr(recall, "abstained", False)),
    )

    return ContextPackResponse(
        query=query_echo,
        pack_text=pack_text,
        neurons=neurons,
        graph_nodes=graph_results,
        truncation=manifest,
        graph_available=graph_ok,
        graph_hint=graph_hint,
        sources=sources,
        confidence=confidence,
        abstained=pack_abstained,
    )


def _graph_query_overlap(query: str, graph_lines: list[BudgetLine]) -> int:
    tokens = query_tokens(query)
    if not tokens or not graph_lines:
        return 0
    best = 0
    for line in graph_lines:
        best = max(
            best,
            count_token_overlap(tokens, f"{line.title} {line.content}"),
        )
    return best


def _should_abstain_pack(
    *,
    query: str,
    seed_refs: list[str] | None,
    recall_abstained: bool,
    neuron_lines: list[BudgetLine],
    graph_lines: list[BudgetLine],
) -> bool:
    """Drop weak FTS neighborhoods when recall abstains and nothing concrete seeded."""
    if seed_refs:
        return False
    if _is_procedure_intent(query):
        return False
    if _query_has_strong_seed(query):
        return False
    if graph_lines and not recall_abstained:
        requested = QueryEvidence.parse(query).code_types
        if any(line.subtype in requested for line in graph_lines):
            return False
    if neuron_lines and not recall_abstained:
        return False
    # Recall abstained (or empty) with no path/symbol seed → do not trust FTS
    # neighborhood (e.g. "unknown" → test_prefetch_unknown_model).
    if recall_abstained or not neuron_lines:
        return True
    return _graph_query_overlap(query, graph_lines) == 0


def _pack_retrieval_confidence(
    *,
    memory_kept: list[BudgetLine],
    graph_kept: list[BudgetLine],
    fts_bm25_by_id: dict[str, float],
    min_bm25_strength: float | None,
    explicit_seed_refs: bool,
    strong_query_seed: bool = False,
    abstained: bool,
) -> Confidence:
    """Label pack trust from retrieval match strength, not item density.

    - Among **final included** memories, pick top by score → ``confidence_for_top_result``.
    - Graph-only packs: ``medium`` only when ``explicit_seed_refs`` or
      ``strong_query_seed``; otherwise ``low``.
    - Never use density/``pack_confidence(kept_count)``. Procedures never raise.
    """
    if memory_kept:
        top = max(memory_kept, key=lambda line: (line.score, -line.priority))
        return confidence_for_top_result(
            abstained=abstained,
            result_count=len(memory_kept),
            top_node_id=top.node_id,
            fts_bm25_by_id=fts_bm25_by_id,
            min_bm25_strength=min_bm25_strength,
        )
    if graph_kept and (explicit_seed_refs or strong_query_seed):
        return "medium"
    return "low"


def compile_pre_tool_pack(
    conn: sqlite3.Connection,
    payload: dict[str, object],
    *,
    config: BrainConfig,
    project_dir: Path | None = None,
) -> ContextPackResponse | None:
    seed = derive_pre_tool_query(payload)
    if seed is None:
        return None
    slots = pre_tool_pack_slots(config)
    seed_refs: list[str] | None = None
    query = seed
    # Path-like PreTool seeds: keep path as seed_ref + stem tokens in the query so
    # unresolved docs/config paths still FTS toward related code (install/codex).
    if "/" in seed or _PATH_RE.search(seed):
        # A shell seed may contain both a path and a symbol. Resolve each
        # separately and include the basename used by file-specific memories.
        parts = seed.split()
        if len(parts) > 1 and _PATH_RE.fullmatch(parts[0]):
            seed_refs = parts
            name = Path(parts[0])
            query = f"{seed} {name.name} {name.stem}"
        else:
            seed_refs = [seed.strip()]
        # Tokenize the project-relative path only. Absolute paths otherwise
        # contribute the machine's directory names ("users noyal desktop …")
        # to the FTS query, diluting it with tokens no neuron can match.
        stems = path_stem_tokens(_project_relative_seed(seed, project_dir))
        if stems:
            query = f"{query} {' '.join(stems)}"
    session_id = None
    for key in ("session_id", "sessionId", "conversation_id", "conversationId"):
        value = payload.get(key)
        if value is not None and str(value).strip():
            session_id = str(value).strip()
            break
    pack = compile_context_pack(
        conn,
        query,
        config=config,
        project_dir=project_dir,
        seed_refs=seed_refs,
        slots=slots,
        session_id=session_id,
        track_injection=False,  # Hook records hits only after delivery deduplication.
    )
    # Inject nothing rather than weak FTS overlap. An unprompted pack that turns
    # out to be boilerplate costs real tokens and teaches the agent to skim past
    # every later pack, including the good ones; an empty injection costs zero.
    if pack.abstained or not pack.truncation.included_ids:
        return None
    return pack

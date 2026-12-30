"""Graph traversal and hybrid FTS/vector seeding for recall."""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from brainkm.models.brain_config import GraphConfig, RecallConfig, SemanticConfig
from brainkm.models.schemas import ImpactSummary
from brainkm.services.abstention import should_abstain_for_query
from brainkm.services.intent import route_query
from brainkm.services.retrieval import dialogue
from brainkm.services.retrieval.activation import EXPAND_RELATIONSHIPS as EXPAND_RELATIONSHIPS
from brainkm.services.retrieval.activation import FLOW_RELATIONSHIPS as FLOW_RELATIONSHIPS
from brainkm.services.retrieval.activation import _ActivationMeta
from brainkm.services.retrieval.activation import bfs_activate as bfs_activate
from brainkm.services.retrieval.activation import parse_relationships as parse_relationships
from brainkm.services.retrieval.activation import ppr_activate as ppr_activate
from brainkm.services.retrieval.activation import (
    relationships_for_traverse as relationships_for_traverse,
)
from brainkm.services.retrieval.lexical import count_token_overlap as count_token_overlap
from brainkm.services.retrieval.lexical import (
    filter_fts_hits_by_overlap as filter_fts_hits_by_overlap,
)
from brainkm.services.retrieval.lexical import fts_search_nodes as fts_search_nodes
from brainkm.services.retrieval.lexical import query_tokens as query_tokens
from brainkm.services.retrieval.lexical import sanitize_fts_query as sanitize_fts_query
from brainkm.services.retrieval.relevance import QueryEvidence
from brainkm.services.retrieval.replacements import replacement_ids
from brainkm.services.semantic import reciprocal_rank_fusion, vector_search_nodes

TYPE_MULTIPLIERS: dict[tuple[str, str | None], float] = {
    ("memory", "decision"): 2.0,
    ("memory", "rule"): 1.8,
    ("memory", "fact"): 1.0,
    ("memory", "error"): 1.5,
    ("memory", "pattern"): 1.2,
    ("memory", "context"): 0.9,
    ("memory", "observation"): 0.4,
    ("memory", "episode"): 0.75,
    ("procedure", None): 1.6,
    ("procedure", "workflow"): 1.7,
    ("procedure", "tool_chain"): 1.6,
    ("code", "file"): 0.8,
    ("code", "function"): 0.85,
    ("code", "class"): 0.85,
    ("concept", None): 1.1,
    ("concept", "tag"): 1.1,
    ("tool", None): 1.0,
    ("session", None): 0.7,
}

DEFAULT_MULTIPLIER = 1.0

UNRESOLVED_TRAVERSE_HINT = (
    "No graph node matched from_ref — pass an exact symbol or file path "
    "(e.g. handle_traverse or brainkm/tools/dispatch.py). "
    "If the graph looks stale, check brain_stats; sync refreshes automatically "
    "or run `brainkm graph sync`."
)

# Concept stubs are indexing glue — exclude from recall/context_pack seeds.
_RECALL_SEED_EXCLUDE_KINDS = frozenset({"concept"})


@dataclass(frozen=True)
class RankedNode:
    node_id: str
    activation: float
    score: float
    kind: str
    subtype: str | None
    title: str
    path: str | None = None
    relationship: str | None = None
    via: str | None = None
    content: str | None = None
    updated_at: str | None = None
    session_id: str | None = None


@dataclass(frozen=True)
class TraversalResult:
    nodes: list[RankedNode]
    hops_explored: int
    abstained: bool = False
    intent: str | None = None
    resolved_id: str | None = None
    hint: str | None = None
    impact_summary: ImpactSummary | None = None
    fts_bm25_by_id: dict[str, float] = field(default_factory=dict)
    candidates: list[dict[str, str]] = field(default_factory=list)
    abstain_reason: str | None = None  # "unresolved" | "ambiguous" | None


def type_multiplier(kind: str, subtype: str | None) -> float:
    if (kind, subtype) in TYPE_MULTIPLIERS:
        return TYPE_MULTIPLIERS[(kind, subtype)]
    return TYPE_MULTIPLIERS.get((kind, None), DEFAULT_MULTIPLIER)


def _decay_multiplier(
    updated_at: str | None,
    use_count: int,
    *,
    half_life_days: float,
) -> float:
    """Recency + use_count damping in (0, 1.5]."""
    use_boost = 1.0 + min(0.5, math.log1p(max(0, use_count)) / 10.0)
    if not updated_at or half_life_days <= 0:
        return use_boost
    try:
        # SQLite datetime('now') is naive UTC-ish; accept ISO too.
        ts = updated_at.replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(ts)
        except ValueError:
            dt = datetime.strptime(updated_at[:19], "%Y-%m-%d %H:%M:%S")
        # Treat naive timestamps as UTC; never strip tzinfo (offset-independent age).
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        else:
            dt = dt.astimezone(UTC)
        age_days = max(0.0, (datetime.now(UTC) - dt).total_seconds() / 86400.0)
    except Exception:  # noqa: BLE001
        return use_boost
    recency = 0.5 ** (age_days / half_life_days)
    return use_boost * (0.35 + 0.65 * recency)


def _feedback_multiplier(conn: sqlite3.Connection, node_id: str) -> float:
    row = conn.execute(
        """
        SELECT injected_count, used_count, ignored_count
        FROM neuron_feedback WHERE node_id = ?
        """,
        (node_id,),
    ).fetchone()
    if row is None:
        return 1.0
    injected, used, ignored = int(row[0]), int(row[1]), int(row[2])
    if injected <= 0 and used <= 0:
        return 1.0
    use_rate = used / max(1, injected + used)
    ignore_rate = ignored / max(1, injected + ignored)
    return max(0.4, min(1.8, 1.0 + use_rate - 0.5 * ignore_rate))


def rank_activated_nodes(
    conn: sqlite3.Connection,
    activations: dict[str, _ActivationMeta],
    *,
    boost_subtypes: tuple[str, ...] = (),
    recall: RecallConfig | None = None,
    direct_match_ids: frozenset[str] | None = None,
    identifiers: frozenset[str] = frozenset(),
    opening: bool = False,
    query: str = "",
) -> list[RankedNode]:
    """Score activated nodes.

    ``direct_match_ids`` are nodes that matched the query text directly (FTS).
    Recall passes them so graph hubs reached purely via ``co_activated`` edges
    cannot outrank literal matches; ``traverse`` leaves it None (structure is
    the point there, so no lexical thumb on the scale).
    """
    if not activations:
        return []

    recall_cfg = recall or RecallConfig()
    placeholders = ",".join("?" for _ in activations)
    rows = conn.execute(
        f"""
        SELECT id, kind, subtype, title, content, confidence, path, use_count, updated_at,
            session_id
        FROM nodes
        WHERE id IN ({placeholders})
          AND (valid_until IS NULL)
        """,
        tuple(activations.keys()),
    ).fetchall()

    has_feedback = (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='neuron_feedback'"
        ).fetchone()
        is not None
    )

    evidence = QueryEvidence.parse(query)
    ranked: list[RankedNode] = []
    for (
        node_id,
        kind,
        subtype,
        title,
        content,
        confidence,
        path,
        use_count,
        updated_at,
        session_id,
    ) in rows:
        info = activations[node_id]
        multiplier = type_multiplier(kind, subtype)
        if subtype in boost_subtypes:
            multiplier *= 1.35
        # Prefer semantic memory over raw observations/episodes in ranking.
        if kind == "memory" and subtype == "observation":
            multiplier *= 0.45
        elif kind == "memory" and subtype == "episode":
            multiplier *= 0.7
        # Literal query matches outrank pure graph expansion. Without this the
        # score carries no lexical signal at all — BM25 only picks seeds, then
        # PPR mass decides order, so a well-connected hub reached via
        # co_activated can bury the neuron that actually answers the query.
        if direct_match_ids and node_id in direct_match_ids:
            multiplier *= recall_cfg.direct_match_boost
            # FTS tokenizes punctuation. Prefer an exact symbol over its component words.
            if identifiers and not identifiers.isdisjoint(query_tokens(f"{title} {content or ''}")):
                multiplier *= 1.25
        multiplier *= evidence.factor(
            kind,
            subtype,
            title,
            (content or "")[: dialogue.OPENING_CHARS] if opening else content or "",
            direct=bool(direct_match_ids and node_id in direct_match_ids),
            linked=info.depth <= 1 and info.relationship != "co_activated",
        )
        score = info.activation * float(confidence) * multiplier
        score *= _decay_multiplier(
            updated_at,
            int(use_count or 0),
            half_life_days=recall_cfg.decay_half_life_days,
        )
        if recall_cfg.feedback_boost and has_feedback:
            score *= _feedback_multiplier(conn, node_id)
        ranked.append(
            RankedNode(
                node_id=node_id,
                activation=info.activation,
                score=score,
                kind=kind,
                subtype=subtype,
                title=title,
                path=path,
                relationship=info.relationship,
                via=info.via,
                content=content,
                updated_at=updated_at,
                session_id=session_id,
            )
        )

    ranked.sort(key=lambda item: item.score, reverse=True)
    return ranked


def hybrid_seed(
    conn: sqlite3.Connection,
    query: str,
    *,
    fts_limit: int = 20,
    semantic: SemanticConfig | None = None,
    prefer_vector: bool = True,
    fts_hits: list[tuple[str, float]] | None = None,
) -> list[tuple[str, float]]:
    """FTS seeds fused with vector hits via RRF when semantic is enabled."""
    fts = (
        fts_hits
        if fts_hits is not None
        else fts_search_nodes(
            conn,
            query,
            limit=fts_limit,
            exclude_kinds=_RECALL_SEED_EXCLUDE_KINDS,
        )
    )
    sem = semantic or SemanticConfig()
    if not sem.enabled or not prefer_vector:
        return [(node_id, max(0.1, abs(score))) for node_id, score in fts]

    vectors = vector_search_nodes(
        conn,
        query,
        limit=sem.vector_limit,
        prefer_onnx=sem.prefer_onnx,
    )
    if not vectors:
        return [(node_id, max(0.1, abs(score))) for node_id, score in fts]

    if getattr(sem, "fusion_mode", "rrf") == "fts_primary":
        # Preserve FTS candidate set; only re-order by vector similarity.
        # Avoids pure-vector noise drowning lexical hits on long chat haystacks.
        vec_scores = {node_id: score for node_id, score in vectors}
        rescored = sorted(
            fts,
            key=lambda item: (vec_scores.get(item[0], -1.0), abs(item[1])),
            reverse=True,
        )
        return [(node_id, max(0.1, abs(score))) for node_id, score in rescored]

    fused = reciprocal_rank_fusion(fts, vectors, k=sem.rrf_k)
    if not fused:
        return [(node_id, max(0.1, abs(score))) for node_id, score in fts]
    return fused


def _conversation_match(
    conn: sqlite3.Connection, query: str, hits: list[tuple[str, float]], config: RecallConfig
) -> bool:
    """Require a matching user turn in a context-only archive."""
    if (
        not hits
        or not dialogue.personal(query)
        or config.abstain_mode != "percentile"
        or abs(hits[0][1]) < max(config.min_recall_score or 0, config.min_bm25_strength or 0)
    ):
        return False
    if conn.execute(
        "SELECT 1 FROM nodes WHERE valid_until IS NULL "
        "AND (kind != 'memory' OR subtype IS NOT 'context') LIMIT 1"
    ).fetchone():
        return False
    terms = dialogue.subject(query)
    ids = [key for key, _ in hits[:5]]
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT content FROM nodes WHERE valid_until IS NULL AND id IN ({placeholders})", ids
    )
    return any(row[0] and terms & dialogue.user_terms(row[0]) for row in rows)


def recall_with_bfs(
    conn: sqlite3.Connection,
    query: str,
    *,
    graph: GraphConfig | None = None,
    recall: RecallConfig | None = None,
    semantic: SemanticConfig | None = None,
    fts_limit: int = 20,
    opening: bool = False,
    project_dir: Path | None = None,
    extra_seed_ids: list[str] | None = None,
) -> TraversalResult:
    """Seed → Expand (typed) → Diversify pipeline for live recall."""
    from brainkm.services.diversify import diversify_ranked
    from brainkm.services.file_history import seed_ids_for_path
    from brainkm.services.remember_links import extract_path_mentions

    graph_cfg = graph or GraphConfig()
    recall_cfg = recall or RecallConfig()
    semantic_cfg = semantic or SemanticConfig()
    routing = route_query(query)

    # Theme-leak / personal prompts: abstain even when keywords collide with neurons.
    off_topic = False
    if recall_cfg.abstain_on_low_confidence:
        from brainkm.services.intent import is_off_domain_query

        off_topic = is_off_domain_query(query)
        if off_topic and not dialogue.personal(query):
            return TraversalResult(
                nodes=[],
                hops_explored=0,
                abstained=True,
                intent=routing.intent.value,
                fts_bm25_by_id={},
            )

    # Abstain / per-result confidence use direct FTS BM25 (concepts excluded from seeds).
    fts_only = fts_search_nodes(
        conn,
        query,
        limit=fts_limit,
        opening=opening,
        exclude_kinds=_RECALL_SEED_EXCLUDE_KINDS,
    )
    # Search explicit hyphenated subjects independently of time and task words.
    # Keep BM25 confidence tied to the original search.
    related = dialogue.related_subjects(query)
    fts_bm25_by_id = {node_id: score for node_id, score in fts_only}

    seeds = hybrid_seed(
        conn,
        query,
        fts_limit=fts_limit,
        semantic=semantic_cfg,
        prefer_vector=routing.prefer_vector or semantic_cfg.enabled,
        fts_hits=fts_only,
    )

    if related and fts_only and dialogue.personal(query):
        extra = fts_search_nodes(
            conn, " ".join(sorted(related)), limit=5, exclude_kinds=_RECALL_SEED_EXCLUDE_KINDS
        )
        ids = [k for k, _ in extra if k not in fts_bm25_by_id]
        if ids:
            placeholders = ",".join("?" for _ in ids)
            rows = conn.execute(
                f"SELECT id,content FROM nodes WHERE valid_until IS NULL AND kind='memory' "
                f"AND subtype='context' AND id IN ({placeholders})",
                ids,
            )
            for key, content in rows:
                if content and related & dialogue.user_terms(content):
                    seeds.append((key, abs(fts_only[0][1])))

    # Path / hook seeds (file-centric neighborhood).
    path_seeds: list[str] = []
    for path in extract_path_mentions(query):
        path_seeds.extend(seed_ids_for_path(conn, path, limit=6))
    if extra_seed_ids:
        path_seeds.extend(extra_seed_ids)
    seed_map = {node_id: max(0.1, float(score)) for node_id, score in seeds}
    for sid in path_seeds:
        seed_map.setdefault(sid, 0.85)
    successors, predecessor_scores = replacement_ids(conn, query, fts_only)
    if successors:
        # Preserve the original BM25 evidence for confidence and abstention.
        strength = max(seed_map.values(), default=1.0)
        for sid in sorted(successors):
            seed_map[sid] = strength * 2
    seeds = list(seed_map.items())

    # Abstain on FTS BM25 distribution when available — skip when path seeds rescue.
    seed_scores = [score for _, score in fts_only] + predecessor_scores
    if not seed_scores:
        seed_scores = [s for _, s in seeds]

    if path_seeds and not off_topic:
        # File-centric seeding is an explicit signal; do not abstain solely on weak BM25.
        pass
    elif off_topic or should_abstain_for_query(
        conn,
        seed_scores,
        recall_cfg,
        project_dir=project_dir,
    ):
        # Only conversation archives can answer personal questions outside
        # project scope. Never relax absolute or user-configured strength floors.
        if not _conversation_match(conn, query, fts_only, recall_cfg):
            return TraversalResult(
                nodes=[],
                hops_explored=0,
                abstained=True,
                intent=routing.intent.value,
                fts_bm25_by_id=fts_bm25_by_id,
            )

    if not seeds:
        return TraversalResult(
            nodes=[],
            hops_explored=0,
            abstained=False,
            intent=routing.intent.value,
            fts_bm25_by_id=fts_bm25_by_id,
        )

    seed_activations = {node_id: max(0.1, float(score)) for node_id, score in seeds}
    expand_rels = frozenset(recall_cfg.expand_relationships) or EXPAND_RELATIONSHIPS

    max_hops = routing.graph_hops if routing.prefer_graph else min(2, routing.graph_hops)
    if recall_cfg.activation == "ppr":
        activations, hops = ppr_activate(
            conn,
            seed_activations,
            damping=recall_cfg.ppr_damping,
            iterations=recall_cfg.ppr_iterations,
            max_activation_nodes=graph_cfg.max_activation_nodes,
            min_weight=graph_cfg.min_edge_weight_to_traverse,
            direction="both",
            relationships=expand_rels,
        )
    else:
        activations, hops = bfs_activate(
            conn,
            seed_activations,
            max_hops=max_hops,
            max_fanout_per_hop=graph_cfg.max_bfs_fanout_per_hop,
            max_activation_nodes=graph_cfg.max_activation_nodes,
            min_weight=graph_cfg.min_edge_weight_to_traverse,
            direction="both",
            relationships=expand_rels,
        )

    ranked = rank_activated_nodes(
        conn,
        activations,
        boost_subtypes=routing.boost_subtypes,
        opening=opening,
        recall=recall_cfg,
        direct_match_ids=frozenset(fts_bm25_by_id),
        query=query,
        identifiers=frozenset(t for t in query_tokens(query) if "_" in t),
    )

    if recall_cfg.rerank:
        from brainkm.services.rerank import rerank_nodes

        ranked = rerank_nodes(query, ranked, enabled=True)

    if routing.time_filter:
        ranked = sorted(
            ranked,
            key=lambda item: (item.score, item.updated_at or ""),
            reverse=True,
        )

    # Let a user-stated subject survive the per-kind cap even when generic
    # recommendation terms dominate the initial ranking.
    anchors = dialogue.advice_subjects(query)
    if anchors and ranked and all(n.subtype == "context" for n in ranked):
        ranked.sort(
            key=lambda n: bool(anchors & dialogue.user_terms(n.content or "")), reverse=True
        )
    ranked = diversify_ranked(
        ranked,
        max_per_session=recall_cfg.max_per_session,
        max_per_kind=dict(recall_cfg.max_per_kind),
    )

    if (
        ranked
        and recall_cfg.abstain_on_low_confidence
        and not path_seeds
        and dialogue.unsupported_request(query, ranked)
    ):
        return TraversalResult(
            nodes=[],
            hops_explored=hops,
            abstained=True,
            intent=routing.intent.value,
            fts_bm25_by_id=fts_bm25_by_id,
        )
    return TraversalResult(
        nodes=ranked,
        hops_explored=hops,
        abstained=False,
        intent=routing.intent.value,
        fts_bm25_by_id=fts_bm25_by_id,
    )


def resolve_node_ref(conn: sqlite3.Connection, ref: str) -> str | None:
    """Resolve a node ID, path, or title fragment to a node id (best-effort)."""
    by_id = conn.execute(
        "SELECT id FROM nodes WHERE id = ? AND valid_until IS NULL",
        (ref,),
    ).fetchone()
    if by_id:
        return by_id[0]

    by_path = conn.execute(
        "SELECT id FROM nodes WHERE path = ? AND valid_until IS NULL LIMIT 1",
        (ref,),
    ).fetchone()
    if by_path:
        return by_path[0]

    hits = fts_search_nodes(conn, ref, limit=1)
    return hits[0][0] if hits else None


@dataclass(frozen=True)
class TraverseRefResolution:
    """Result of strict traverse from_ref / to_ref resolution."""

    resolved_id: str | None
    hint: str | None = None
    candidates: list[dict[str, str]] = field(default_factory=list)
    abstain_reason: str | None = None  # "unresolved" | "ambiguous"


def resolve_traverse_ref(conn: sqlite3.Connection, ref: str) -> TraverseRefResolution:
    """Resolve traverse refs with abstention on ambiguous FTS matches.

    Exact id or path wins. Otherwise FTS top-3:
    - exact title match (prefer code on collision) resolves;
    - single hit resolves;
    - top BM25 clearly stronger (|top| >= 2×|second| and top > 0) resolves;
    - exact ties / ratio < 2 → abstain as ``ambiguous`` (prefer abstain over
      wrong blast-radius; the 2× floor is a conservative untuned heuristic).

    Candidate labels are outbound-sanitized before inclusion in hints.
    """
    from brainkm.services.outbound import sanitize_untrusted_agent_text

    cleaned = (ref or "").strip()
    if not cleaned:
        return TraverseRefResolution(
            resolved_id=None,
            hint=UNRESOLVED_TRAVERSE_HINT,
            abstain_reason="unresolved",
        )

    by_id = conn.execute(
        "SELECT id FROM nodes WHERE id = ? AND valid_until IS NULL",
        (cleaned,),
    ).fetchone()
    if by_id:
        return TraverseRefResolution(resolved_id=by_id[0])

    by_path = conn.execute(
        "SELECT id, title, path FROM nodes WHERE path = ? AND valid_until IS NULL LIMIT 1",
        (cleaned,),
    ).fetchone()
    if by_path:
        return TraverseRefResolution(resolved_id=by_path[0])

    hits = fts_search_nodes(conn, cleaned, limit=3)
    if not hits:
        return TraverseRefResolution(
            resolved_id=None,
            hint=UNRESOLVED_TRAVERSE_HINT,
            abstain_reason="unresolved",
        )

    def _row(node_id: str):
        return conn.execute(
            "SELECT id, kind, title, path FROM nodes WHERE id = ?",
            (node_id,),
        ).fetchone()

    def _candidate(node_id: str, score: float) -> dict[str, str]:
        row = _row(node_id)
        label = node_id
        if row:
            raw_label = (row["path"] or row["title"] or node_id)[:120]
            label = sanitize_untrusted_agent_text(
                raw_label,
                placeholder="[redacted candidate]",
            )
        return {
            "node_id": node_id,
            "label": label,
            "bm25": f"{score:.3f}",
        }

    # Prefer exact title match among FTS hits (avoids near-zero BM25 ties in
    # tiny corpora where memory bodies also mention the symbol).
    needle = cleaned.casefold()
    exact_title: list[tuple[str, float]] = []
    for nid, sc in hits:
        row = _row(nid)
        if row and (row["title"] or "").casefold() == needle:
            exact_title.append((nid, sc))
    if len(exact_title) == 1:
        return TraverseRefResolution(resolved_id=exact_title[0][0])
    if len(exact_title) > 1:
        # Prefer code nodes on exact title collision.
        code_exact = [
            (nid, sc) for nid, sc in exact_title if (_row(nid) and _row(nid)["kind"] == "code")
        ]
        if len(code_exact) == 1:
            return TraverseRefResolution(resolved_id=code_exact[0][0])

    if len(hits) == 1:
        return TraverseRefResolution(resolved_id=hits[0][0])

    top_id, top_score = hits[0]
    _second_id, second_score = hits[1]
    top_mag = abs(float(top_score))
    second_mag = abs(float(second_score))
    # Ratio == 1 (exact tie) and ratio < 2 → abstain.
    if top_mag >= max(second_mag * 2.0, second_mag + 1e-9) and top_mag > 0:
        return TraverseRefResolution(resolved_id=top_id)

    candidates = [_candidate(nid, sc) for nid, sc in hits[:3]]
    labels = ", ".join(c["label"] or c["node_id"] for c in candidates)
    hint = (
        f"Ambiguous from_ref matched multiple nodes ({labels}). "
        "Pass an exact node id or file path, or a more specific symbol."
    )
    return TraverseRefResolution(
        resolved_id=None,
        hint=hint,
        candidates=candidates,
        abstain_reason="ambiguous",
    )


def traverse(
    conn: sqlite3.Connection,
    from_ref: str,
    *,
    to_ref: str | None = None,
    max_hops: int = 1,
    relationship: str | None = None,
    direction: Literal["out", "in", "both"] = "both",
    graph: GraphConfig | None = None,
) -> TraversalResult:
    """Explicit graph hop from a resolved reference (structural flow edges by default)."""
    from brainkm.services.impact import compute_impact_summary

    cfg = graph or GraphConfig()
    max_hops = min(max(max_hops, 1), 2)
    rels = relationships_for_traverse(relationship)

    resolved = resolve_traverse_ref(conn, from_ref)
    start_id = resolved.resolved_id
    if start_id is None:
        return TraversalResult(
            nodes=[],
            hops_explored=0,
            resolved_id=None,
            hint=resolved.hint or UNRESOLVED_TRAVERSE_HINT,
            abstained=True,
            candidates=list(resolved.candidates),
            abstain_reason=resolved.abstain_reason or "unresolved",
        )

    seed_activations = {start_id: 1.0}
    activations, hops = bfs_activate(
        conn,
        seed_activations,
        max_hops=max_hops,
        max_fanout_per_hop=cfg.max_bfs_fanout_per_hop,
        max_activation_nodes=cfg.max_activation_nodes,
        min_weight=cfg.min_edge_weight_to_traverse,
        direction=direction,
        relationships=rels,
    )

    if to_ref is not None:
        target = resolve_traverse_ref(conn, to_ref)
        target_id = target.resolved_id
        if target_id is None or target_id not in activations:
            return TraversalResult(
                nodes=[],
                hops_explored=hops,
                resolved_id=start_id,
                abstained=True,
                abstain_reason=(
                    (target.abstain_reason or "unresolved") if target_id is None else "unresolved"
                ),
                candidates=list(target.candidates) if target_id is None else [],
                hint=(
                    target.hint
                    if target_id is None
                    else (
                        f"Resolved {start_id} but to_ref was not reached within "
                        f"{max_hops} hop(s) (direction={direction}). "
                        "Try max_hops=2, direction=both, or relationship=*."
                    )
                ),
            )
        activations = {target_id: activations[target_id]}

    # Drop the seed — agents already know from_ref; neighbors are the answer.
    neighbor_activations = {
        node_id: meta for node_id, meta in activations.items() if node_id != start_id
    }
    ranked = rank_activated_nodes(conn, neighbor_activations)
    impact = compute_impact_summary(
        conn,
        neighbor_activations,
        seed_id=None,
    )
    hint = None
    if not ranked:
        hint = (
            f"Resolved {start_id} but found no neighbors in {hops} hop(s) "
            f"(direction={direction}). Try direction=both, max_hops=2, "
            "or relationship=* to include references/co_activated."
        )
    return TraversalResult(
        nodes=ranked,
        hops_explored=hops,
        resolved_id=start_id,
        hint=hint,
        impact_summary=impact,
    )

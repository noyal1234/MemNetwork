"""Pack graph for context pack."""

from __future__ import annotations

import re
import sqlite3

from brainkm.models.brain_config import BrainConfig
from brainkm.models.schemas import NeuronResult
from brainkm.services.budget import (
    BudgetLine,
    line_tokens,
)
from brainkm.services.outbound import filter_outbound_text
from brainkm.services.retrieval.pack_render import _to_budget_line, _to_neuron_result
from brainkm.services.retrieval.seeds import extract_seed_candidates, path_stem_tokens
from brainkm.services.search import (
    TraversalResult,
    count_token_overlap,
    fts_search_nodes,
    query_tokens,
    traverse,
)

_MAX_SEEDS = 3
_MAX_GRAPH_NODES = 10


_ACTION_TITLE_RE = re.compile(r"^\.?action_[A-Za-z]")


def resolve_pack_code_ref(conn: sqlite3.Connection, ref: str) -> str | None:
    """Pack-local code resolve: prefer subtype file, then class, then other code.

    Does not change shared ``resolve_code_node_for_path``.
    Unresolved refs return None (caller silently drops).

    Never returns non-code nodes (commits/concepts via FTS) — those poisoned
    PreTool neighborhoods when a docs path like ``codex.md`` matched a commit.
    """
    text = (ref or "").strip()
    if not text:
        return None
    by_id = conn.execute(
        """
        SELECT id FROM nodes
        WHERE id = ? AND valid_until IS NULL AND kind = 'code'
        """,
        (text,),
    ).fetchone()
    if by_id:
        return str(by_id[0])

    row = conn.execute(
        """
        SELECT id FROM nodes
        WHERE path = ? AND valid_until IS NULL AND kind = 'code'
        ORDER BY CASE subtype
            WHEN 'file' THEN 0
            WHEN 'class' THEN 1
            ELSE 2
        END, id ASC
        LIMIT 1
        """,
        (text,),
    ).fetchone()
    if row:
        return str(row[0])

    # Title / fragment — code kind only via FTS then subtype order.
    hits = fts_search_nodes(conn, text, limit=8)
    code_hits: list[tuple[str, str | None]] = []
    for node_id, _score in hits:
        crow = _node_row(conn, node_id)
        if crow is None or crow["kind"] != "code":
            continue
        code_hits.append((node_id, crow["subtype"]))
    if not code_hits:
        return None
    code_hits.sort(
        key=lambda item: (
            0 if item[1] == "file" else 1 if item[1] == "class" else 2,
            item[0],
        )
    )
    return code_hits[0][0]


def _resolve_seed_ref_ids(
    conn: sqlite3.Connection,
    seed_refs: list[str] | None,
) -> list[str]:
    """Resolve seed_refs; silently drop unresolved paths/ids."""
    out: list[str] = []
    seen: set[str] = set()
    for ref in seed_refs or []:
        node_id = resolve_pack_code_ref(conn, ref)
        if node_id is None or node_id in seen:
            continue
        seen.add(node_id)
        out.append(node_id)
    return out


def _memories_about_seeds(
    conn: sqlite3.Connection,
    seed_code_ids: list[str],
) -> set[str]:
    if not seed_code_ids:
        return set()
    placeholders = ",".join("?" for _ in seed_code_ids)
    rows = conn.execute(
        f"""
        SELECT DISTINCT e.from_id
        FROM edges e
        JOIN nodes n ON n.id = e.from_id
        WHERE e.to_id IN ({placeholders})
          AND e.relationship IN ('about_file', 'about_symbol')
          AND n.kind = 'memory'
          AND n.valid_until IS NULL
        """,
        tuple(seed_code_ids),
    ).fetchall()
    return {str(row[0]) for row in rows}


def _rerank_graph_neighborhood(
    conn: sqlite3.Connection,
    scored: dict[str, float],
    *,
    query: str,
    seed_ids: list[str],
    seed_refs: list[str] | None,
) -> list[tuple[str, float]]:
    """Rerank traverse hits by query/seed overlap; light action_* demotion."""
    overlap_blob = " ".join([query, *(seed_refs or [])])
    tokens = query_tokens(overlap_blob)
    seed_set = set(seed_ids)
    ranked: list[tuple[str, float, int, bool]] = []
    for node_id, activation in scored.items():
        row = _node_row(conn, node_id)
        if row is None or row["kind"] != "code":
            continue
        title = (row["title"] or "").strip()
        overlap = count_token_overlap(tokens, f"{title} {row['path'] or ''}")
        is_action = bool(_ACTION_TITLE_RE.match(title.lstrip(".")))
        # Demotion only when overlap is zero (tie-break/penalty, not a hard ban).
        penalty = 0.35 if is_action and overlap == 0 else 1.0
        final = (activation + float(overlap) * 2.0) * penalty
        pinned = node_id in seed_set
        ranked.append((node_id, final, overlap, pinned))
    # Pins first, then score.
    ranked.sort(key=lambda item: (0 if item[3] else 1, -item[1], item[0]))
    return [(node_id, score) for node_id, score, _ov, _pin in ranked]


def _node_row(conn: sqlite3.Connection, node_id: str) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT id, kind, subtype, title, content, token_count, path
        FROM nodes
        WHERE id = ? AND valid_until IS NULL
        """,
        (node_id,),
    ).fetchone()


def _fts_code_seed_ids(conn: sqlite3.Connection, query: str, *, limit: int = 3) -> list[str]:
    """BM25 hits filtered to kind=code — structural fallback, not embeddings."""
    hits = fts_search_nodes(conn, query, limit=max(limit * 4, 8))
    out: list[str] = []
    for node_id, _score in hits:
        row = _node_row(conn, node_id)
        if row is None or row["kind"] != "code":
            continue
        out.append(node_id)
        if len(out) >= limit:
            break
    return out


def _resolve_graph_seeds(
    conn: sqlite3.Connection,
    query: str,
    *,
    explicit: list[str] | None = None,
) -> list[str]:
    """Resolve up to _MAX_SEEDS code node ids from candidates, then FTS fallback."""
    resolved: list[str] = []
    seen: set[str] = set()

    def add_id(node_id: str | None) -> None:
        if not node_id or node_id in seen:
            return
        row = _node_row(conn, node_id)
        if row is None or row["kind"] != "code":
            return
        seen.add(node_id)
        resolved.append(node_id)

    for candidate in extract_seed_candidates(query, explicit=explicit):
        # Prefer pack-local file-first resolve for path-like candidates.
        add_id(resolve_pack_code_ref(conn, candidate))
        if len(resolved) >= _MAX_SEEDS:
            return resolved

    if not resolved:
        # Path-only PreTool seeds (e.g. docs/install/codex.md) often have no code
        # node — FTS on path stems finds install/codex builders instead of commits.
        stems = path_stem_tokens(query)
        fts_query = " ".join(stems) if stems else query
        for node_id in _fts_code_seed_ids(conn, fts_query, limit=_MAX_SEEDS):
            add_id(node_id)

    return resolved


def _collect_graph_neighborhood(
    conn: sqlite3.Connection,
    seed_ids: list[str],
    *,
    config: BrainConfig,
    query: str = "",
    seed_refs: list[str] | None = None,
) -> tuple[list[BudgetLine], list[NeuronResult]]:
    """Traverse up to 2 hops from each seed; query-rerank; demote bare action_*."""
    scored: dict[str, float] = {}
    for seed_id in seed_ids:
        # Seeds are the query anchors — keep them even though traverse omits self.
        scored[seed_id] = max(scored.get(seed_id, 0.0), 1.0)
        traversal = traverse(
            conn,
            seed_id,
            max_hops=2,
            direction="both",
            graph=config.graph,
        )
        for ranked in traversal.nodes:
            prev = scored.get(ranked.node_id)
            if prev is None or ranked.score > prev:
                scored[ranked.node_id] = ranked.score

    ordered = _rerank_graph_neighborhood(
        conn,
        scored,
        query=query,
        seed_ids=seed_ids,
        seed_refs=seed_refs,
    )
    lines: list[BudgetLine] = []
    results: list[NeuronResult] = []
    for node_id, score in ordered[:_MAX_GRAPH_NODES]:
        row = _node_row(conn, node_id)
        if row is None or row["kind"] != "code":
            continue
        line = _to_budget_line(row)
        lines.append(
            BudgetLine(
                node_id=line.node_id,
                kind=line.kind,
                subtype=line.subtype,
                title=line.title,
                content=line.content,
                tokens=line.tokens,
                priority=line.priority,
                score=float(score),
            )
        )
        results.append(_to_neuron_result(row, score=score))
    return lines, results


def indexed_symbol_match(
    recall: TraversalResult, requested: tuple[str, ...]
) -> tuple[list[BudgetLine], list[NeuronResult]]:
    """Return one active symbol from direct evidence without assuming a full graph."""
    # An indexed symbol can answer a location question even before a
    # complete graph import. Never infer a call tree or emit raw AST data.
    for node in recall.nodes:
        if node.kind != "code" or node.subtype not in requested:
            continue
        if node.node_id not in recall.fts_bm25_by_id and not (
            node.via in recall.fts_bm25_by_id
            and node.relationship in {"about_symbol", "relates_to", "defines"}
        ):
            continue
        safe = filter_outbound_text(node.title, node.path, require_noise_gate=False)
        if safe is None:
            continue
        path = safe.content or ""
        line = BudgetLine(
            node.node_id,
            node.kind,
            node.subtype,
            safe.title,
            path,
            line_tokens(safe.title, path),
            1,
            node.score,
        )
        result = NeuronResult(
            node_id=node.node_id,
            kind=node.kind,
            subtype=node.subtype,
            title=safe.title,
            path=path,
            score=node.score,
        )
        return [line], [result]
    return [], []

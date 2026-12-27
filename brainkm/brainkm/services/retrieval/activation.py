"""Activation for search."""

from __future__ import annotations

import sqlite3
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Literal

# Structural edges for traverse (excludes noisy references / co_activated by default).
FLOW_RELATIONSHIPS = frozenset(
    {
        "calls",
        "imports",
        "imports_from",
        "defines",
        "contains",
        "method",
        "uses",
        "inherits",
    }
)

# Default expand allowlist for recall PPR/BFS (typed nodal neighborhood).
EXPAND_RELATIONSHIPS = frozenset(
    {
        "about_file",
        "about_symbol",
        "mentions_concept",
        "implements_concept",
        "supersedes",
        "calls",
        "imports",
        "imports_from",
        "defines",
        "contains",
        "method",
        "uses",
        "inherits",
        "co_activated",
        "spawned",
        "distilled_from",
        "relates_to",
    }
)


def parse_relationships(relationship: str | None) -> frozenset[str] | None:
    """Parse a single relationship or comma-separated list. ``*`` means no filter."""
    if relationship is None:
        return None
    text = relationship.strip()
    if not text:
        return None
    if text == "*":
        return None
    parts = frozenset(part.strip() for part in text.split(",") if part.strip())
    return parts or None


def relationships_for_traverse(relationship: str | None) -> frozenset[str] | None:
    """Default to structural flow edges; ``*`` disables the filter."""
    if relationship is None:
        return FLOW_RELATIONSHIPS
    return parse_relationships(relationship)


@dataclass
class _ActivationMeta:
    activation: float
    depth: int
    via: str | None = None
    relationship: str | None = None


def _neighbors_for_node(
    conn: sqlite3.Connection,
    node_id: str,
    *,
    min_weight: float,
    relationships: frozenset[str] | None,
    direction: Literal["out", "in", "both"],
) -> list[tuple[str, float, str]]:
    """Load edges for a single node (indexed lookups)."""
    neighbors: list[tuple[str, float, str]] = []
    rel_sql = ""
    rel_params: tuple[object, ...] = ()
    if relationships:
        placeholders = ",".join("?" for _ in relationships)
        rel_sql = f" AND relationship IN ({placeholders})"
        rel_params = tuple(sorted(relationships))

    if direction in ("out", "both"):
        rows = conn.execute(
            f"""
            SELECT to_id, weight, relationship
            FROM edges
            WHERE from_id = ? AND weight >= ?{rel_sql}
            ORDER BY weight DESC
            """,
            (node_id, min_weight, *rel_params),
        ).fetchall()
        neighbors.extend((row[0], float(row[1]), row[2]) for row in rows)
    if direction in ("in", "both"):
        rows = conn.execute(
            f"""
            SELECT from_id, weight, relationship
            FROM edges
            WHERE to_id = ? AND weight >= ?{rel_sql}
            ORDER BY weight DESC
            """,
            (node_id, min_weight, *rel_params),
        ).fetchall()
        neighbors.extend((row[0], float(row[1]), row[2]) for row in rows)
    return neighbors


def bfs_activate(
    conn: sqlite3.Connection,
    seed_activations: dict[str, float],
    *,
    max_hops: int,
    max_fanout_per_hop: int,
    max_activation_nodes: int,
    min_weight: float,
    direction: Literal["out", "in", "both"] = "both",
    relationship: str | None = None,
    relationships: frozenset[str] | None = None,
) -> tuple[dict[str, _ActivationMeta], int]:
    """Weighted multi-hop BFS from seeded node activations using per-node edge queries."""
    rels = relationships if relationships is not None else parse_relationships(relationship)
    meta: dict[str, _ActivationMeta] = {
        node_id: _ActivationMeta(activation=act, depth=0)
        for node_id, act in seed_activations.items()
    }
    frontier: deque[tuple[str, int]] = deque((node_id, 0) for node_id in seed_activations)
    max_depth_seen = 0

    while frontier and len(meta) < max_activation_nodes:
        node_id, depth = frontier.popleft()
        max_depth_seen = max(max_depth_seen, depth)
        if depth >= max_hops:
            continue

        neighbors = _neighbors_for_node(
            conn,
            node_id,
            min_weight=min_weight,
            relationships=rels,
            direction=direction,
        )
        neighbors.sort(key=lambda item: item[1], reverse=True)
        for neighbor_id, edge_weight, rel in neighbors[:max_fanout_per_hop]:
            if len(meta) >= max_activation_nodes and neighbor_id not in meta:
                break

            parent_activation = meta[node_id].activation
            propagated = parent_activation * edge_weight
            existing = meta.get(neighbor_id)
            if existing is not None and propagated <= existing.activation:
                continue

            meta[neighbor_id] = _ActivationMeta(
                activation=propagated,
                depth=depth + 1,
                via=node_id,
                relationship=rel,
            )
            frontier.append((neighbor_id, depth + 1))
            max_depth_seen = max(max_depth_seen, depth + 1)

    return meta, max_depth_seen


def ppr_activate(
    conn: sqlite3.Connection,
    seed_activations: dict[str, float],
    *,
    damping: float = 0.85,
    iterations: int = 8,
    max_activation_nodes: int = 500,
    min_weight: float = 0.3,
    direction: Literal["out", "in", "both"] = "both",
    relationship: str | None = None,
    relationships: frozenset[str] | None = None,
) -> tuple[dict[str, _ActivationMeta], int]:
    """Personalized PageRank seeded from retrieval hits; uses edge weights (incl. co_activated)."""
    if not seed_activations:
        return {}, 0

    rels = relationships if relationships is not None else parse_relationships(relationship)
    seed_sum = sum(seed_activations.values()) or 1.0
    personal: dict[str, float] = {k: v / seed_sum for k, v in seed_activations.items()}

    # Build local subgraph via expansion from seeds.
    candidate: set[str] = set(seed_activations)
    frontier = list(seed_activations.keys())
    hop = 0
    while frontier and len(candidate) < max_activation_nodes and hop < 3:
        hop += 1
        nxt: list[str] = []
        for node_id in frontier:
            for neighbor_id, _, _ in _neighbors_for_node(
                conn,
                node_id,
                min_weight=min_weight,
                relationships=rels,
                direction=direction,
            ):
                if neighbor_id not in candidate and len(candidate) < max_activation_nodes:
                    candidate.add(neighbor_id)
                    nxt.append(neighbor_id)
        frontier = nxt

    adjacency: dict[str, list[tuple[str, float, str]]] = {}
    out_weight: dict[str, float] = defaultdict(float)
    for node_id in candidate:
        neighbors = _neighbors_for_node(
            conn,
            node_id,
            min_weight=min_weight,
            relationships=rels,
            direction=direction,
        )
        # Prefer higher-weight edges; keep bounded fanout.
        neighbors.sort(key=lambda item: item[1], reverse=True)
        neighbors = neighbors[:50]
        adjacency[node_id] = neighbors
        for neighbor_id, weight, _ in neighbors:
            if neighbor_id in candidate:
                out_weight[node_id] += weight

    scores = {node_id: personal.get(node_id, 0.0) for node_id in candidate}
    for _ in range(iterations):
        new_scores = {
            node_id: (1.0 - damping) * personal.get(node_id, 0.0) for node_id in candidate
        }
        for node_id, neighbors in adjacency.items():
            mass = scores.get(node_id, 0.0)
            total_w = out_weight.get(node_id, 0.0)
            if total_w <= 0.0:
                # Dangling: redistribute to personalization.
                for seed_id, p_mass in personal.items():
                    new_scores[seed_id] = new_scores.get(seed_id, 0.0) + damping * mass * p_mass
                continue
            for neighbor_id, weight, _ in neighbors:
                if neighbor_id not in candidate:
                    continue
                new_scores[neighbor_id] = new_scores.get(neighbor_id, 0.0) + (
                    damping * mass * (weight / total_w)
                )
        scores = new_scores

    # via/relationship: strongest incoming from a seed when available.
    via_map: dict[str, tuple[str | None, str | None]] = {s: (None, None) for s in seed_activations}
    for node_id in candidate:
        if node_id in via_map:
            continue
        best: tuple[float, str, str] | None = None
        for other_id in seed_activations:
            for neighbor_id, weight, rel in adjacency.get(other_id, []):
                if neighbor_id == node_id and (best is None or weight > best[0]):
                    best = (weight, other_id, rel)
        if best is not None:
            via_map[node_id] = (best[1], best[2])
        else:
            via_map[node_id] = (None, None)

    meta = {
        node_id: _ActivationMeta(
            activation=max(0.0, act),
            depth=0 if node_id in seed_activations else 1,
            via=via_map.get(node_id, (None, None))[0],
            relationship=via_map.get(node_id, (None, None))[1],
        )
        for node_id, act in scores.items()
        if act > 1e-9
    }
    return meta, hop

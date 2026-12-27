"""Lexical for search."""

from __future__ import annotations

import re
import sqlite3

_FTS_TOKEN = re.compile(r"[\w.-]+", re.UNICODE)
_TOKEN_BOUNDARY = re.compile(r"[\w.-]+", re.UNICODE)


def query_tokens(query: str) -> list[str]:
    """Lowercased word tokens from a user query."""
    return [token.lower() for token in _TOKEN_BOUNDARY.findall(query)]


def count_token_overlap(query_tokens_list: list[str], text: str) -> int:
    """Count query tokens that appear in ``text`` (word boundary or substring for longer tokens)."""
    if not query_tokens_list:
        return 0
    lower = text.lower()
    hits = 0
    for token in query_tokens_list:
        if re.search(rf"\b{re.escape(token)}\b", lower):
            hits += 1
        elif len(token) >= 4 and token in lower:
            hits += 1
    return hits


# In routing questions the caller delegates and the receiving layer dispatches.
# Treat the verbs as one concept, never as two independent matches.
_ROUTING_VERBS = frozenset(
    {
        "delegate",
        "delegates",
        "delegated",
        "delegating",
        "dispatch",
        "dispatches",
        "dispatched",
        "dispatching",
    }
)


def filter_fts_hits_by_overlap(
    conn: sqlite3.Connection,
    hits: list[tuple[str, float]],
    query: str,
    *,
    min_overlap: int = 2,
) -> list[tuple[str, float]]:
    """Drop weak OR-FTS hits that share fewer than ``min_overlap`` query tokens."""
    tokens = list(dict.fromkeys(query_tokens(query)))
    if len(tokens) < min_overlap:
        return hits
    routing = not _ROUTING_VERBS.isdisjoint(tokens)
    anchors = [t for t in tokens if t not in _ROUTING_VERBS] if routing else tokens
    # Bound SQLite parameters and stream candidate bodies one at a time.
    # Reapply the mask to the original list to preserve BM25 order and scores.
    matched: set[str] = set()
    batch_size = min(500, conn.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER))
    for offset in range(0, len(hits), batch_size):
        ids = [node_id for node_id, _ in hits[offset : offset + batch_size]]
        placeholders = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"SELECT id, title, content FROM nodes WHERE valid_until IS NULL "
            f"AND id IN ({placeholders})",
            ids,
        )
        for node_id, title, content in rows:
            text = f"{title or ''} {content or ''}"
            overlap = count_token_overlap(anchors, text)
            if routing and not _ROUTING_VERBS.isdisjoint(query_tokens(text)):
                overlap += 1
            if overlap >= min_overlap:
                matched.add(node_id)
    return [hit for hit in hits if hit[0] in matched]


def sanitize_fts_query(query: str) -> str:
    """Normalize user text into a safe FTS5 MATCH expression."""
    tokens = _FTS_TOKEN.findall(query)
    if not tokens:
        return '""'
    return " OR ".join(f'"{token}"' for token in tokens[:20])


def fts_search_nodes(
    conn: sqlite3.Connection,
    query: str,
    *,
    limit: int = 20,
    exclude_kinds: frozenset[str] | None = None,
) -> list[tuple[str, float]]:
    """Return (node_id, bm25_score) pairs from nodes_fts.

    SQLite FTS5 ``bm25()`` is more-negative-better; callers gate on magnitude.
    """
    match_query = sanitize_fts_query(query)
    excluded = exclude_kinds or frozenset()
    if excluded:
        placeholders = ",".join("?" for _ in excluded)
        rows = conn.execute(
            f"""
            SELECT n.id, bm25(nodes_fts) AS score
            FROM nodes_fts
            JOIN nodes n ON n.rowid = nodes_fts.rowid
            WHERE nodes_fts MATCH ?
              AND (n.valid_until IS NULL)
              AND n.kind NOT IN ({placeholders})
            ORDER BY score
            LIMIT ?
            """,
            (match_query, *sorted(excluded), limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT n.id, bm25(nodes_fts) AS score
            FROM nodes_fts
            JOIN nodes n ON n.rowid = nodes_fts.rowid
            WHERE nodes_fts MATCH ?
              AND (n.valid_until IS NULL)
            ORDER BY score
            LIMIT ?
            """,
            (match_query, limit),
        ).fetchall()
    hits = [(row[0], float(row[1])) for row in rows]
    return filter_fts_hits_by_overlap(conn, hits, query)

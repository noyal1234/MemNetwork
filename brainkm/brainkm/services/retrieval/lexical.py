"""Lexical retrieval with bounded FTS expansion and topic overlap checks."""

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


# Expand a concept only when there is another, independent topic to anchor it.
# Alternatives in a group are a single signal even if the document has several.
_HANDLER = frozenset({"handler", "handlers", "dispatch", "dispatches", "dispatcher"})
_PROTECTION = frozenset({"secret", "secrets", "redact", "redaction", "masking", "scrub"})
_FILLER = frozenset("a an the how do we is are for of to out keep from prevent in on our".split())


def canonical_topic(word: str) -> str:
    """Keep the routing concept consistent between FTS and pack selection."""
    return "dispatch" if word in _ROUTING_VERBS else word


def _concept_terms(tokens: list[str]) -> tuple[frozenset[str], set[str]] | None:
    words = set(tokens)
    if words.intersection({"handler", "handlers"}) and words.isdisjoint(_ROUTING_VERBS):
        group = _HANDLER
    elif words.intersection({"secret", "secrets"}) and words.intersection(
        {"prevent", "keep", "out"}
    ):
        group = _PROTECTION
    else:
        return None
    topics = words - group - _FILLER
    if not topics:
        return None
    topics.update({t[:-1] for t in topics if len(t) > 3 and t.endswith("s")})
    return group, topics


def _specific_terms(query: str) -> set[str]:
    """Distinctive terms in a keyword list may describe separate documents."""
    return {
        t.lower()
        for t in _FTS_TOKEN.findall(query)[:20]
        if len(t) >= 5 and (re.search(r"[a-z][A-Z]", t) or "_" in t or "-" in t)
    }


def _has_specific_match(text: str, tokens: list[str], specific: set[str]) -> bool:
    words = query_tokens(text)
    if any(w in specific or any(w.startswith(t + "_") for t in specific) for w in words):
        return True
    # Require corroboration for ordinary words: e.g. "auto save" and
    # "autosave", or both the noun "validation" and its verb "validate".
    joined = {a + b for a, b in zip(words, words[1:])}
    distinct = set(words)
    for token in tokens:
        if len(token) >= 7 and token in joined:
            return True
        if token.endswith("tion") and token in distinct and len(token) >= 7:
            stem = token[:-3]
            if stem in distinct or stem + "e" in distinct:
                return True
    return False


def filter_fts_hits_by_overlap(
    conn: sqlite3.Connection,
    hits: list[tuple[str, float]],
    query: str,
    *,
    min_overlap: int = 2,
    opening: bool = False,
) -> list[tuple[str, float]]:
    """Drop weak OR-FTS hits that share fewer than ``min_overlap`` query tokens."""
    from brainkm.services.retrieval.dialogue import OPENING_CHARS

    raw_tokens = query_tokens(query)[:20]
    tokens = list(dict.fromkeys(raw_tokens))
    if len(tokens) < min_overlap:
        return hits
    concept = _concept_terms(raw_tokens) if min_overlap == 2 else None
    keyword_list = len(tokens) >= 4 and "?" not in query and _FILLER.isdisjoint(tokens)
    specific = _specific_terms(query) if keyword_list else set()
    partial: set[str] = set()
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
            if opening and content:
                content = content[:OPENING_CHARS]
            text = f"{title or ''} {content or ''}"
            if concept is not None:
                group, topics = concept
                words = set(query_tokens(text))
                if not group.isdisjoint(words) and not topics.isdisjoint(words):
                    matched.add(node_id)
                continue
            overlap = count_token_overlap(anchors, text)
            if routing and not _ROUTING_VERBS.isdisjoint(query_tokens(text)):
                overlap += 1
            if overlap >= min_overlap:
                matched.add(node_id)
            elif keyword_list and min_overlap == 2 and _has_specific_match(text, tokens, specific):
                partial.add(node_id)
    # Never let an isolated single-term collision rescue an otherwise empty query.
    if matched:
        matched.update(partial)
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
    opening: bool = False,
    exclude_kinds: frozenset[str] | None = None,
) -> list[tuple[str, float]]:
    """Return (node_id, bm25_score) pairs from the selected FTS index.

    SQLite FTS5 ``bm25()`` is more-negative-better; callers gate on magnitude.
    """
    concept = _concept_terms(query_tokens(query)[:20])
    if concept:
        group, topics = concept
        match_query = (
            f"({sanitize_fts_query(' '.join(sorted(group)))}) AND "
            f"({sanitize_fts_query(' '.join(sorted(topics)))})"
        )
    else:
        match_query = sanitize_fts_query(query)
    index = "openings_fts" if opening else "nodes_fts"
    excluded = exclude_kinds or frozenset()
    placeholders = ",".join("?" for _ in excluded)
    kind_filter = f"AND n.kind NOT IN ({placeholders})" if excluded else ""
    # Score in the inverted index before reading full rows. If archived or
    # excluded records fill the window, retry without restricting candidates.
    rows = conn.execute(
        f"""
        SELECT n.id, hit.score
        FROM (
            SELECT rowid AS rid, bm25({index}) AS score
            FROM {index} WHERE {index} MATCH ?
            ORDER BY score LIMIT ?
        ) AS hit
        LEFT JOIN nodes n ON n.rowid = hit.rid AND n.valid_until IS NULL {kind_filter}
        ORDER BY hit.score, hit.rid
        """,
        (match_query, limit, *sorted(excluded)),
    ).fetchall()
    if any(row[0] is None for row in rows):
        rows = conn.execute(
            f"""
            SELECT n.id, bm25({index}) AS score
            FROM {index} JOIN nodes n ON n.rowid = {index}.rowid
            WHERE {index} MATCH ? AND n.valid_until IS NULL {kind_filter}
            ORDER BY score LIMIT ?
            """,
            (match_query, *sorted(excluded), limit),
        ).fetchall()
    hits = [(row[0], float(row[1])) for row in rows]
    return filter_fts_hits_by_overlap(conn, hits, query, opening=opening)

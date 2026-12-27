"""Directional lookup for questions about a successor, never its retired source."""

import re
import sqlite3

from brainkm.services.retrieval.lexical import query_tokens, sanitize_fts_query

_QUESTION = re.compile(r"^\s*(?:what (?:replaced|superseded)|replacement for)\s+(.+)", re.I)
_TRANSITION = re.compile(
    r"(?i:\b(?:used\b[^.!?\n]{1,100}\bbefore|replaced by|migrated to|switched to))"
    r"\s+([A-Z][A-Za-z0-9_]{1,40})\b",
    re.ASCII,
)


def replacement_ids(
    conn: sqlite3.Connection, query: str, hits: list[tuple[str, float]]
) -> tuple[set[str], list[float]]:
    """Return active successors and lexical scores for explicit predecessor matches."""
    match = _QUESTION.match(query)
    if not match:
        return set(), []
    terms = [
        t
        for t in query_tokens(match[1])
        if t not in {"the", "our", "with", "old"} and any(c.isalnum() for c in t)
    ][:12]
    if not terms:
        return set(), []

    # An explicit supersedes edge points from current to previous. Match the
    # previous title/body without returning it or admitting unrelated old nodes.
    expression = " AND ".join(f'"{t}"' for t in terms)
    direct = conn.execute(
        """SELECT current.id, bm25(nodes_fts) FROM nodes_fts
           JOIN nodes previous ON previous.rowid=nodes_fts.rowid
           JOIN edges e ON e.to_id=previous.id AND e.relationship='supersedes'
           JOIN nodes current ON current.id=e.from_id
           WHERE nodes_fts MATCH ? AND current.valid_until IS NULL
             AND current.kind='memory' ORDER BY bm25(nodes_fts), current.id LIMIT 5""",
        (expression,),
    ).fetchall()
    if direct or not hits or len(terms) < 2:
        return {key for key, _ in direct}, [score for _, score in direct]

    # Older records can describe a transition in prose. Require a matching
    # predecessor and a separate active title naming both successor and topic.
    ids = [node_id for node_id, _ in hits[:5]]
    placeholders = ",".join("?" for _ in ids)
    candidates = conn.execute(
        f"""SELECT id, title, content FROM nodes WHERE id IN ({placeholders})
            AND kind='memory' AND valid_until IS NULL""",
        ids,
    )
    records = {key: (title, body) for key, title, body in candidates}
    for source in ids:
        if source not in records:
            continue
        title, body = records[source]
        text = f"{title} {body or ''}"
        if not set(terms).issubset(re.findall(r"\w+", text.lower())):
            continue
        transition = _TRANSITION.search(text)
        if not transition:
            continue
        successor = transition[1].lower()
        if successor in terms or not (transition[1].isupper() or "_" in successor):
            continue
        rows = conn.execute(
            """SELECT n.id, n.title FROM nodes_fts JOIN nodes n ON n.rowid=nodes_fts.rowid
               WHERE nodes_fts MATCH ? AND n.valid_until IS NULL AND n.kind='memory'
                 AND n.id != ? ORDER BY bm25(nodes_fts) LIMIT 10""",
            ("title : " + sanitize_fts_query(successor), source),
        )
        linked = {
            key
            for key, name in rows
            if successor in query_tokens(name) and set(terms).intersection(query_tokens(name))
        }
        if linked:
            return linked, []
    return set(), []

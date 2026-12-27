"""SQLite access for neuron records. Transactions belong to the caller."""

import sqlite3

from brainkm.models.neuron import NeuronRecord


def _row_to_record(row: sqlite3.Row) -> NeuronRecord:
    return NeuronRecord(
        id=row["id"],
        kind=row["kind"],
        subtype=row["subtype"],
        title=row["title"],
        content=row["content"],
        valid_from=row["valid_from"],
        valid_until=row["valid_until"],
        session_id=row["session_id"],
    )


def get_node(conn: sqlite3.Connection, node_id: str) -> NeuronRecord | None:
    row = conn.execute(
        """
        SELECT id, kind, subtype, title, content, valid_from, valid_until, session_id
        FROM nodes
        WHERE id = ?
        """,
        (node_id,),
    ).fetchone()
    return _row_to_record(row) if row else None


def insert_neuron(
    conn: sqlite3.Connection,
    *,
    neuron_id: str,
    kind: str,
    subtype: str | None,
    title: str,
    body: str,
    path: str | None,
    tags_json: str,
    source: str | None,
    confidence: float,
    tokens: int,
    effective_valid_from: str,
    now: str,
    session_id: str | None,
) -> None:
    conn.execute(
        """
        INSERT INTO nodes (
          id, kind, subtype, title, content, path, tags, source,
          confidence, token_count, valid_from, ingested_at, session_id,
          created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            neuron_id,
            kind,
            subtype,
            title,
            body,
            path,
            tags_json,
            source,
            confidence,
            tokens,
            effective_valid_from,
            now,
            session_id,
            now,
            now,
        ),
    )


def latest_context(conn: sqlite3.Connection, session_id: str | None) -> NeuronRecord | None:
    row = conn.execute(
        """
        SELECT id, kind, subtype, title, content, valid_from, valid_until, session_id
        FROM nodes
        WHERE valid_until IS NULL AND kind = 'memory' AND subtype = 'context'
          AND (? IS NULL OR session_id = ?)
        ORDER BY created_at DESC LIMIT 1
        """,
        (session_id or None, session_id),
    ).fetchone()
    return _row_to_record(row) if row else None


def active_nodes(conn: sqlite3.Connection, at: str, kind: str | None) -> list[NeuronRecord]:
    params: list[str] = [at, at]
    kind_clause = ""
    if kind is not None:
        kind_clause = "AND kind = ?"
        params.append(kind)

    rows = conn.execute(
        f"""
        SELECT id, kind, subtype, title, content, valid_from, valid_until, session_id
        FROM nodes
        WHERE valid_from <= ?
          AND (valid_until IS NULL OR valid_until > ?)
          {kind_clause}
        ORDER BY created_at ASC
        """,
        params,
    ).fetchall()
    return [_row_to_record(row) for row in rows]

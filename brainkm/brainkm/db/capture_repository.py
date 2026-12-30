"""Capture queries using the caller's connection and transaction."""

import sqlite3

from brainkm.models.distill import StoredChunk


def persist_message_chunks(conn: sqlite3.Connection, chunks: list[StoredChunk]) -> None:
    conn.executemany(
        """
        INSERT INTO session_chunks (id, session_id, role, content, ts)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(id) DO NOTHING
        """,
        [(c.id, c.session_id, c.role, c.content, c.ts) for c in chunks],
    )


def legacy_batches(conn: sqlite3.Connection, session_id: str) -> list[list[sqlite3.Row]]:
    """Old captures used ULIDs and one timestamp per complete transcript snapshot."""
    batches: dict[str, list[sqlite3.Row]] = {}
    for row in conn.execute(
        """SELECT id, role, content, ts FROM session_chunks
           WHERE session_id = ? AND length(id) = 26 ORDER BY ts, rowid""",
        (session_id,),
    ):
        batches.setdefault(row["ts"], []).append(row)
    return sorted(batches.values(), key=len, reverse=True)


def insert_sources(conn: sqlite3.Connection, chunk_ids: list[str], neuron_id: str, ts: str) -> None:
    conn.executemany(
        "INSERT OR IGNORE INTO chunk_sources (chunk_id, neuron_id, distill_ts) VALUES (?, ?, ?)",
        [(chunk_id, neuron_id, ts) for chunk_id in chunk_ids],
    )


def known_chunks(conn: sqlite3.Connection, session_id: str, mode: str) -> set[str]:
    return {
        row[0]
        for row in conn.execute(
            """SELECT c.id FROM session_chunks c
           JOIN ingested_sessions s ON s.session_id = c.session_id
           WHERE c.session_id = ? AND s.distill_mode = ?""",
            (session_id, mode),
        )
    }


def is_session_ingested(conn: sqlite3.Connection, fingerprint: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM ingested_sessions WHERE fingerprint = ?",
        (fingerprint,),
    ).fetchone()
    return row is not None


def mark_session_ingested(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    fingerprint: str,
    distill_mode: str,
    neuron_count: int,
    ingested_at: str,
) -> None:
    conn.execute(
        """
        INSERT INTO ingested_sessions (
          session_id, fingerprint, distill_mode, neuron_count, ingested_at
        )
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(session_id) DO UPDATE SET
          fingerprint = excluded.fingerprint,
          distill_mode = excluded.distill_mode,
          neuron_count = excluded.neuron_count,
          ingested_at = excluded.ingested_at
        """,
        (session_id, fingerprint, distill_mode, neuron_count, ingested_at),
    )


def matching_captures(conn: sqlite3.Connection, bodies: list[str]) -> list[sqlite3.Row]:
    """Batch exact-body matches, including archived rows outside the recent window."""
    if not bodies:
        return []
    marks = ",".join("?" for _ in bodies)
    return conn.execute(
        f"""SELECT id, title, content, subtype, valid_until FROM nodes
            WHERE kind='memory' AND source GLOB 'capture:*' AND content IN ({marks})
            ORDER BY valid_until IS NULL DESC, created_at DESC""",
        bodies,
    ).fetchall()


def unseen_sources(conn: sqlite3.Connection, node_id: str, chunk_ids: list[str]) -> list[str]:
    known = {
        row[0]
        for row in conn.execute("SELECT chunk_id FROM chunk_sources WHERE neuron_id=?", (node_id,))
    }
    return [cid for cid in chunk_ids if cid not in known]


def is_user_statement(conn: sqlite3.Connection, chunk_id: str, session: str, body: str) -> bool:
    return (
        conn.execute(
            """SELECT 1 FROM session_chunks WHERE id=? AND session_id=?
           AND role='user' AND trim(content)=?""",
            (chunk_id, session, body),
        ).fetchone()
        is not None
    )


def scoped_choices(conn: sqlite3.Connection, scope: str) -> list[sqlite3.Row]:
    """Use FTS only for candidates. Require verbatim user provenance for retirement."""
    return conn.execute(
        """SELECT n.id, n.content, n.source, n.user_pinned, n.confidence,
                  EXISTS (SELECT 1 FROM chunk_sources s JOIN session_chunks c ON c.id=s.chunk_id
                          WHERE s.neuron_id=n.id AND c.session_id=n.session_id
                          AND c.role='user' AND trim(c.content)=n.content) AS user_confirmed
           FROM nodes_fts JOIN nodes n ON n.rowid=nodes_fts.rowid
           WHERE nodes_fts MATCH ? AND n.kind='memory' AND n.subtype IN ('decision','fact')
             AND n.valid_until IS NULL""",
        ('content:"' + scope.replace('"', '""') + '"',),
    ).fetchall()


def affected_digests(conn: sqlite3.Connection, node_id: str) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            """SELECT n.id FROM edges e JOIN nodes n ON n.id=e.from_id
           WHERE e.to_id=? AND e.relationship='distilled_from'
             AND n.source GLOB 'capture_episode:*' AND n.subtype='episode'
             AND n.user_pinned=0 AND n.confidence<1 AND n.valid_until IS NULL""",
            (node_id,),
        )
    ]


def active_session_captures(conn: sqlite3.Connection, session_id: str) -> set[str]:
    """Count transcript memories across checkpoints, excluding episodes and observations."""
    return {
        r[0]
        for r in conn.execute(
            """SELECT id FROM nodes WHERE session_id=? AND valid_until IS NULL
           AND kind='memory' AND source GLOB 'capture:*'""",
            (session_id,),
        )
    }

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

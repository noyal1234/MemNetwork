"""Persist session chunks and chunk_sources provenance."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import replace

from brainkm.adapters.capture import CaptureChunk, prepare_capture_chunk
from brainkm.adapters.redaction import RedactionBlockedError
from brainkm.logging_config import get_logger
from brainkm.models.distill import ParsedTranscript, StoredChunk, TranscriptRound
from brainkm.services.audit import append_event, utc_now_iso

logger = get_logger("services.chunks")


def prepare_message_chunks(
    transcript: ParsedTranscript,
    *,
    ts: str | None = None,
) -> list[StoredChunk]:
    """Prepare sanitized chunks without opening a write transaction."""
    timestamp = ts or utc_now_iso()
    stored: list[StoredChunk] = []

    for message in transcript.messages:
        try:
            prepared = prepare_capture_chunk(
                CaptureChunk(
                    content=message.text,
                    role=message.role,
                    session_id=transcript.session_id,
                )
            )
        except RedactionBlockedError as exc:
            logger.warning(
                "Skipped session chunk blocked by redaction session=%s role=%s: %s",
                transcript.session_id,
                message.role,
                exc,
            )
            continue
        # Stable across checkpoint retries and append-only transcript growth.
        # Include position so intentional repetitions remain separate messages.
        identity = json.dumps(
            [transcript.session_id, message.line_no, message.role, prepared.chunk.content],
            separators=(",", ":"),
        )
        chunk_id = hashlib.sha256(identity.encode()).hexdigest()
        stored.append(
            StoredChunk(
                id=chunk_id,
                session_id=transcript.session_id,
                role=message.role,
                content=prepared.chunk.content,
                ts=timestamp,
                line_no=message.line_no,
            )
        )
    return stored


def persist_message_chunks(conn: sqlite3.Connection, chunks: list[StoredChunk]) -> None:
    conn.executemany(
        """
        INSERT INTO session_chunks (id, session_id, role, content, ts)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(id) DO NOTHING
        """,
        [(c.id, c.session_id, c.role, c.content, c.ts) for c in chunks],
    )


def prepare_distill_rounds(
    transcript: ParsedTranscript, chunks: list[StoredChunk], known_ids: set[str]
) -> tuple[tuple[TranscriptRound, ...], dict[int, list[str]]]:
    """Build provider input and provenance from exactly the same accepted messages."""
    by_line = {c.line_no: c for c in chunks}
    rounds = []
    ids = {}
    for turn in transcript.rounds:
        messages = tuple(
            replace(message, text=by_line[message.line_no].content)
            for message in turn.messages
            if message.line_no in by_line
        )
        chunk_ids = [by_line[m.line_no].id for m in messages]
        if any(chunk_id not in known_ids for chunk_id in chunk_ids):
            rounds.append(replace(turn, messages=messages))
            ids[turn.round_index] = chunk_ids
    return tuple(rounds), ids


def link_chunk_sources(
    conn: sqlite3.Connection,
    *,
    chunk_ids: list[str],
    neuron_id: str,
    distill_ts: str | None = None,
) -> None:
    timestamp = distill_ts or utc_now_iso()
    for chunk_id in chunk_ids:
        conn.execute(
            """
            INSERT OR IGNORE INTO chunk_sources (chunk_id, neuron_id, distill_ts)
            VALUES (?, ?, ?)
            """,
            (chunk_id, neuron_id, timestamp),
        )

    append_event(
        conn,
        "distilled_from",
        node_id=neuron_id,
        payload={"chunk_ids": chunk_ids},
        ts=timestamp,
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


def reuse_legacy_chunks(conn: sqlite3.Connection, chunks: list[StoredChunk]) -> None:
    """Reuse a matching ordered snapshot, including repeated messages at distinct positions."""
    if not chunks:
        return
    for batch in legacy_batches(conn, chunks[0].session_id):
        if all((c.role, c.content) == (r["role"], r["content"]) for c, r in zip(chunks, batch)):
            for i, row in enumerate(batch[: len(chunks)]):
                chunks[i] = replace(chunks[i], id=row["id"])
            return

"""Write a memory and its indexes together inside the caller's transaction."""

from __future__ import annotations

import sqlite3

from brainkm.models.brain_config import BrainConfig
from brainkm.services.chunks import link_chunk_sources
from brainkm.services.memory import NeuronRecord, remember_neuron
from brainkm.services.neuron_index import index_neuron_links


def write_indexed_memory(
    conn: sqlite3.Connection,
    *,
    config: BrainConfig,
    source: str,
    title: str,
    content: str,
    subtype: str | None,
    session_id: str | None,
    tags: list[str] | None,
    kind: str = "memory",
    confidence: float = 1.0,
    chunk_ids: list[str] | None = None,
) -> tuple[NeuronRecord, list[str]]:
    """Return the stored record and linked code IDs without committing the caller's work."""
    # Releasing the outermost SQLite savepoint would implicitly commit.
    opened = not conn.in_transaction
    if opened:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT indexed_memory")
    try:
        # Captured rules and decisions retain the full original body.
        preserve_body = chunk_ids is not None and subtype in {"decision", "rule"}
        record = remember_neuron(
            conn,
            title=title,
            content=content,
            kind=kind,
            subtype=subtype,
            tags=tags,
            session_id=session_id,
            source=source,
            confidence=confidence,
            compress=config.compression.write_time and not preserve_body,
            max_body_tokens=config.compression.max_body_tokens,
            semantic_enabled=config.semantic_enabled(),
        )
        if chunk_ids is not None:
            link_chunk_sources(conn, chunk_ids=chunk_ids, neuron_id=record.id)
        # Omitting tags makes the indexer read the sanitized values from SQLite.
        linked = index_neuron_links(
            conn, record.id, title=record.title, content=record.content, kind=record.kind
        )
    except Exception:
        if opened:
            conn.rollback()
        elif conn.in_transaction:
            conn.execute("ROLLBACK TO indexed_memory")
            conn.execute("RELEASE indexed_memory")
        raise
    conn.execute("RELEASE indexed_memory")
    return record, linked

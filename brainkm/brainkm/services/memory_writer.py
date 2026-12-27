"""Write a memory and its indexes together inside the caller's transaction."""

from __future__ import annotations

import sqlite3

from brainkm.db.transactions import atomic_write
from brainkm.models.brain_config import BrainConfig
from brainkm.services.chunks import link_chunk_sources
from brainkm.services.memory import NeuronRecord, remember_neuron


def write_memory(
    conn: sqlite3.Connection,
    *,
    config: BrainConfig | None = None,
    source: str,
    title: str,
    content: str | None,
    subtype: str | None = "fact",
    session_id: str | None = None,
    tags: list[str] | None = None,
    kind: str = "memory",
    confidence: float = 1.0,
    node_id: str | None = None,
    path: str | None = None,
    valid_from: str | None = None,
    compress: bool | None = None,
    max_body_tokens: int | None = None,
    index_links: bool = True,
    derived_from: str | None = None,
    chunk_ids: list[str] | None = None,
) -> tuple[NeuronRecord, list[str]]:
    """Return the stored record and linked code IDs without committing the caller's work."""
    with atomic_write(conn):
        if compress is None:
            compress = config.compression.write_time if config else False
        if max_body_tokens is None:
            max_body_tokens = config.compression.max_body_tokens if config else 120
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
            path=path,
            node_id=node_id,
            valid_from=valid_from,
            compress=compress,
            max_body_tokens=max_body_tokens,
            semantic_enabled=config.semantic_enabled() if config else False,
        )
        if chunk_ids is not None:
            link_chunk_sources(conn, chunk_ids=chunk_ids, neuron_id=record.id)
        if derived_from is not None:
            from brainkm.services.lifecycle import insert_distilled_from_edge

            insert_distilled_from_edge(conn, from_id=record.id, to_id=derived_from)
        linked = []
        if index_links:
            # Generated concepts use this writer too, without recursive indexing.
            from brainkm.services.neuron_index import index_neuron_links

            # The indexer reads sanitized tags from the stored row.
            linked = index_neuron_links(
                conn, record.id, title=record.title, content=record.content, kind=record.kind
            )
    return record, linked


# Original entry point for MCP and transcript capture.
write_indexed_memory = write_memory

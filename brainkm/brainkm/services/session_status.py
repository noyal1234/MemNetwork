"""Session context neuron — read/write subtype=context memory."""

from __future__ import annotations

import sqlite3

from brainkm.db.neuron_repository import latest_context
from brainkm.services.memory import NeuronRecord, forget_neuron
from brainkm.services.memory_writer import write_memory


def get_session_status(
    conn: sqlite3.Connection,
    *,
    session_id: str | None = None,
) -> NeuronRecord | None:
    return latest_context(conn, session_id)


def set_session_status(
    conn: sqlite3.Connection,
    *,
    title: str,
    body: str,
    session_id: str | None = None,
) -> NeuronRecord:
    previous = latest_context(conn, session_id)
    record, _ = write_memory(
        conn,
        index_links=False,
        title=title,
        content=body,
        kind="memory",
        subtype="context",
        tags=["session_status"],
        session_id=session_id,
        source="session_status",
    )
    if previous is not None and previous.id != record.id:
        forget_neuron(
            conn,
            previous.id,
            reason="superseded by newer session_status",
        )
    return record

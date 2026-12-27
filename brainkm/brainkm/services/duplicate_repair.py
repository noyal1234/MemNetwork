"""Conservative, reversible cleanup of repeated automatic captures."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from brainkm.db.paths import brain_db_path
from brainkm.services.chunks import legacy_batches
from brainkm.services.memory import supersede_neuron


@dataclass(frozen=True)
class DuplicateRepair:
    chunks: int
    memories: int
    backup: Path | None = None


def _chunk_pairs(conn: sqlite3.Connection):
    sessions = conn.execute(
        """SELECT DISTINCT session_id FROM session_chunks WHERE length(id)=26
           AND session_id <> ''"""
    )
    for (session,) in sessions:
        batches = legacy_batches(conn, session)
        if len(batches) < 2:
            continue
        # Only coalesce unambiguous, append-only histories. Never group on text alone.
        longest = batches[0]
        if any(
            (a["role"], a["content"]) != (b["role"], b["content"])
            for batch in batches[1:]
            for a, b in zip(batch, longest)
        ):
            continue
        for batch in batches[1:]:
            for old, keep in zip(batch, longest):
                yield old["id"], keep["id"]


def _memory_pairs(conn: sqlite3.Connection):
    return conn.execute(
        """WITH ranked AS (
            SELECT id, user_pinned, first_value(id) OVER (
                PARTITION BY session_id, source, subtype, title, content, tags, path
                ORDER BY user_pinned DESC, confidence DESC, use_count DESC, created_at, id
            ) AS survivor
            FROM nodes WHERE kind='memory' AND valid_until IS NULL AND session_id <> ''
            AND (source LIKE 'capture:%' OR source='handover:context'
                 OR source GLOB 'capture_episode:*')
        ) SELECT id, survivor FROM ranked WHERE id <> survivor AND user_pinned=0"""
    ).fetchall()


def _backup(db: Path) -> Path:
    # A separate reader sees the committed snapshot while the repair holds the writer lock.
    with NamedTemporaryFile(dir=db.parent, prefix="before-dedup-", suffix=".db", delete=False) as f:
        path = Path(f.name)
    with closing(sqlite3.connect(db)) as reader, closing(sqlite3.connect(path)) as dest:
        reader.backup(dest)
        if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("Backup integrity check failed")
    return path


def repair_duplicates(project_dir: Path | None, *, apply: bool = False) -> DuplicateRepair:
    db = brain_db_path(project_dir).resolve()
    mode = "rw" if apply else "ro"
    with closing(sqlite3.connect(f"{db.as_uri()}?mode={mode}", uri=True, timeout=10)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
        chunks = list(_chunk_pairs(conn))
        memories = _memory_pairs(conn)
        if not apply or not (chunks or memories):
            return DuplicateRepair(len(chunks), len(memories))
        backup = _backup(db)
        for old, keep in chunks:
            conn.execute(
                """INSERT OR IGNORE INTO chunk_sources(chunk_id, neuron_id, distill_ts)
                   SELECT ?, neuron_id, distill_ts FROM chunk_sources WHERE chunk_id=?""",
                (keep, old),
            )
            conn.execute("DELETE FROM session_chunks WHERE id=?", (old,))
        for old, keep in memories:
            conn.execute(
                """INSERT OR IGNORE INTO chunk_sources(chunk_id, neuron_id, distill_ts)
                   SELECT chunk_id, ?, distill_ts FROM chunk_sources WHERE neuron_id=?""",
                (keep, old),
            )
            supersede_neuron(conn, old, replacement_id=keep, reasoning="Exact capture duplicate")
        for table in ("nodes_fts", "session_fts"):
            conn.execute(f"INSERT INTO {table}({table},rank) VALUES('integrity-check',1)")
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("Broken references after duplicate repair")
        conn.commit()
        return DuplicateRepair(len(chunks), len(memories), backup)

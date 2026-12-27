"""Inspect one SQLite snapshot without running migrations or changing journal mode."""

import sqlite3
from contextlib import closing
from pathlib import Path

from brainkm.db.paths import migrations_dir


def inspect_database(path: Path) -> dict[str, object]:
    if not path.is_file():
        return {"status": "missing"}
    uri = path.resolve().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as conn:
            conn.execute("PRAGMA query_only = ON")
            conn.execute("BEGIN")
            tables = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if "schema_migrations" not in tables:
                return {"status": "uninitialized"}
            applied = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
            pending = sorted(
                p.stem for p in migrations_dir().glob("*.sql") if p.stem not in applied
            )
            missing = sorted(
                {"nodes", "edges", "nodes_fts", "session_fts", "node_embeddings"} - tables
            )
            report: dict[str, object] = {
                "journal_mode": conn.execute("PRAGMA journal_mode").fetchone()[0],
                "applied_migrations": len(applied),
                "pending_migrations": pending,
                "missing_tables": missing,
            }
            if pending or missing:
                return {**report, "status": "schema_incomplete"}
            quick_ok = conn.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
            fk_ok = conn.execute("PRAGMA foreign_key_check").fetchone() is None
            active, embedded = conn.execute("""
                SELECT COUNT(*), COUNT(e.node_id)
                FROM nodes n LEFT JOIN node_embeddings e ON e.node_id = n.id
                WHERE n.kind = 'memory' AND n.valid_until IS NULL
            """).fetchone()
            return {
                **report,
                "status": "ok" if quick_ok and fk_ok else "integrity_error",
                "quick_check_ok": quick_ok,
                "foreign_keys_ok": fk_ok,
                "active_memories": active,
                "embedded_memories": embedded,
            }
    except sqlite3.Error:
        return {"status": "unreadable"}

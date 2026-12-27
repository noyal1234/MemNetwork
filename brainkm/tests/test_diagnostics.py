import json
import sqlite3
from contextlib import closing

from typer.testing import CliRunner

from brainkm.cli import app
from brainkm.db.connection import connect
from brainkm.services.memory_writer import write_memory


def report(root, expected_exit):
    result = CliRunner().invoke(app, ["diagnostics", "--project-dir", str(root)])
    assert result.exit_code == expected_exit, result.output
    assert "private-marker" not in result.stdout
    return json.loads(result.stdout)


def test_no_database_created(tmp_path):
    assert report(tmp_path, 1)["database"]["status"] == "missing"
    assert not (tmp_path / ".brain").exists()
    folder = tmp_path / ".brain"
    folder.mkdir()
    db = folder / "brain.db"
    db.touch()
    assert report(tmp_path, 1)["database"]["status"] == "uninitialized"
    db.write_bytes(b"private-marker is not a database")
    assert report(tmp_path, 1)["database"]["status"] == "unreadable"


def test_read_only_status_and_config(tmp_path, brain_db):
    with closing(connect(brain_db)) as conn:
        write_memory(conn, title="private-marker", content="private-marker", source="manual")
        conn.commit()
    before = brain_db.read_bytes()
    database = report(tmp_path, 0)["database"]
    assert database["active_memories"] == 1
    assert database["embedded_memories"] == 0
    assert database["foreign_keys_ok"] and database["quick_check_ok"]
    assert brain_db.read_bytes() == before
    (brain_db.parent / "config.json").write_text("private-marker")
    assert report(tmp_path, 1)["config"]["status"] == "invalid"


def test_pending_migration_is_not_applied(tmp_path, brain_db):
    with closing(sqlite3.connect(brain_db)) as conn:
        conn.execute("DELETE FROM schema_migrations")
        conn.commit()
    for _ in range(2):
        database = report(tmp_path, 1)["database"]
        assert database["pending_migrations"]
        assert database["applied_migrations"] == 0

"""Nested writes that leave commit ownership with the caller."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def atomic_write(conn: sqlite3.Connection) -> Iterator[None]:
    # Releasing an outermost SQLite savepoint implicitly commits.
    opened = not conn.in_transaction
    if opened:
        conn.execute("BEGIN")
    conn.execute("SAVEPOINT memory_write")
    try:
        yield
    except BaseException:
        if opened:
            conn.rollback()
        elif conn.in_transaction:
            conn.execute("ROLLBACK TO memory_write")
            conn.execute("RELEASE memory_write")
        raise
    else:
        conn.execute("RELEASE memory_write")

"""Availability of the optional opening-turn index."""

import sqlite3


def has_long_archive(conn: sqlite3.Connection) -> bool:
    # Older read-only brains keep using the regular FTS path.
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='long_dialogues'").fetchone():
        return False
    if not conn.execute(
        """SELECT 1 FROM nodes WHERE valid_until IS NULL AND kind='memory' AND subtype='context'
           AND (content GLOB '[[]user]*' OR content GLOB '[[]assistant]*')
           AND length(content)>4000 LIMIT 1"""
    ).fetchone():
        return False
    return not conn.execute(
        """SELECT 1 FROM nodes WHERE valid_until IS NULL AND
        (kind!='memory' OR subtype IS NOT 'context' OR content IS NULL OR
        (content NOT GLOB '[[]user]*' AND content NOT GLOB '[[]assistant]*')) LIMIT 1"""
    ).fetchone()

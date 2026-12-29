"""V2: Human review queue for auto-captured neurons."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from brainkm.db.paths import brain_dir
from brainkm.services.audit import append_event, utc_now_iso
from brainkm.services.memory import forget_neuron, get_node


@dataclass(frozen=True)
class ReviewItem:
    node_id: str
    title: str
    subtype: str | None
    confidence: float


def pending_dir(project_dir: Path | None = None) -> Path:
    path = brain_dir(project_dir) / "pending"
    path.mkdir(parents=True, exist_ok=True)
    return path


def enqueue_for_review(
    conn: sqlite3.Connection,
    node_id: str,
    *,
    project_dir: Path | None = None,
) -> Path:
    record = get_node(conn, node_id)
    if record is None:
        msg = f"node not found: {node_id}"
        raise ValueError(msg)
    row = conn.execute(
        "SELECT confidence FROM nodes WHERE id = ?",
        (node_id,),
    ).fetchone()
    confidence = float(row["confidence"]) if row else 1.0
    payload = {
        "node_id": node_id,
        "title": record.title,
        "subtype": record.subtype,
        "confidence": confidence,
    }
    out = pending_dir(project_dir) / f"{node_id}.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out


def list_pending(project_dir: Path | None = None) -> list[ReviewItem]:
    items: list[ReviewItem] = []
    for path in sorted((brain_dir(project_dir) / "pending").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        items.append(
            ReviewItem(
                node_id=data["node_id"],
                title=data["title"],
                subtype=data.get("subtype"),
                confidence=float(data.get("confidence", 0.5)),
            )
        )
    return items


def approve_pending(
    node_id: str,
    *,
    conn: sqlite3.Connection | None = None,
    project_dir: Path | None = None,
) -> bool:
    path = pending_dir(project_dir) / f"{node_id}.json"
    if conn is None:
        try:
            path.unlink()
        except FileNotFoundError:
            return False
        return True

    started = not conn.in_transaction
    if started:
        conn.execute("BEGIN IMMEDIATE")
    if not path.is_file():
        if started:
            conn.rollback()
        return False
    with conn:
        original = path.read_bytes()
        conn.execute("UPDATE nodes SET confidence = 1.0 WHERE id = ?", (node_id,))
        _finish_review(conn, path, original)
    return True


def reject_pending(
    node_id: str,
    *,
    conn: sqlite3.Connection,
    project_dir: Path | None = None,
) -> bool:
    return archive_pending_for_review(node_id, conn=conn, project_dir=project_dir) is not None


@dataclass(frozen=True)
class ReviewArchive:
    node_id: str
    archived_at: str | None
    pending_bytes: bytes


def archive_pending_for_review(
    node_id: str, *, conn: sqlite3.Connection, project_dir: Path | None = None
) -> ReviewArchive | None:
    """Archive a queued node and retain the data needed to undo a new archive."""
    path = pending_dir(project_dir) / f"{node_id}.json"
    started = not conn.in_transaction
    if started:
        conn.execute("BEGIN IMMEDIATE")
    if not path.is_file():
        if started:
            conn.rollback()
        return None
    with conn:
        pending_bytes = path.read_bytes()
        archived_at = utc_now_iso()
        node = forget_neuron(conn, node_id, reason="review_rejected", effective_at=archived_at)
        _finish_review(conn, path, pending_bytes)
    return ReviewArchive(
        node_id, archived_at if node.valid_until == archived_at else None, pending_bytes
    )


def _finish_review(conn: sqlite3.Connection, path: Path, original: bytes) -> None:
    path.unlink()
    try:
        conn.commit()
    except sqlite3.Error:
        path.write_bytes(original)
        raise


def restore_pending(
    archive: ReviewArchive, *, conn: sqlite3.Connection, project_dir: Path | None = None
) -> bool:
    """Restore the exact archive and queue entry if neither has changed."""
    if archive.archived_at is None:
        return False
    path = pending_dir(project_dir) / f"{archive.node_id}.json"
    conn.execute("BEGIN IMMEDIATE")
    with conn:
        node = get_node(conn, archive.node_id)
        if node is None or node.valid_until != archive.archived_at or path.exists():
            return False
        append_event(
            conn, "review_restored", node_id=archive.node_id,
            payload={"archived_at": archive.archived_at},
        )
        restored = get_node(conn, archive.node_id)
        if restored is None or restored.valid_until is not None:
            raise RuntimeError("Review restoration was not applied")
        try:
            pending = path.open("xb")
        except FileExistsError:
            conn.rollback()
            return False
        try:
            with pending:
                pending.write(archive.pending_bytes)
            conn.commit()
        except (OSError, sqlite3.Error):
            path.unlink(missing_ok=True)
            raise
    return True

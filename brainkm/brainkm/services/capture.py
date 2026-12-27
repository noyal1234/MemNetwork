"""Session capture pipeline — sanitize and distill before taking the writer lock."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from brainkm.adapters.distill import distill_rounds_with_timeout, get_distill_adapter
from brainkm.adapters.redaction import RedactionBlockedError
from brainkm.adapters.transcript_v1 import parse_transcript_text
from brainkm.db.connection import connect
from brainkm.db.migrate import migrate
from brainkm.db.paths import brain_db_path
from brainkm.logging_config import get_logger
from brainkm.models.brain_config import BrainConfig
from brainkm.models.distill import CaptureResult
from brainkm.services.chunks import (
    link_chunk_sources,
    persist_message_chunks,
    prepare_distill_rounds,
    prepare_message_chunks,
    reuse_legacy_chunks,
)
from brainkm.services.config_loader import load_brain_config
from brainkm.services.memory import new_ulid, remember_neuron
from brainkm.services.quality import existing_neuron_fingerprints, filter_distilled
from brainkm.services.review import enqueue_for_review

logger = get_logger("services.capture")


def transcript_fingerprint(raw_bytes: bytes) -> str:
    return hashlib.sha256(raw_bytes).hexdigest()


def is_session_ingested(conn: sqlite3.Connection, fingerprint: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM ingested_sessions WHERE fingerprint = ?",
        (fingerprint,),
    ).fetchone()
    return row is not None


def mark_session_ingested(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    fingerprint: str,
    distill_mode: str,
    neuron_count: int,
) -> None:
    from brainkm.services.audit import utc_now_iso

    conn.execute(
        """
        INSERT INTO ingested_sessions (
          session_id, fingerprint, distill_mode, neuron_count, ingested_at
        )
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(session_id) DO UPDATE SET
          fingerprint = excluded.fingerprint,
          distill_mode = excluded.distill_mode,
          neuron_count = excluded.neuron_count,
          ingested_at = excluded.ingested_at
        """,
        (session_id, fingerprint, distill_mode, neuron_count, utc_now_iso()),
    )


def capture_transcript_file(
    transcript_path: Path,
    *,
    project_dir: Path | None = None,
    config: BrainConfig | None = None,
    session_id: str | None = None,
    db_path: Path | None = None,
    skip_duplicate: bool = True,
    distill_timeout_seconds: int | None = None,
    allowed_subtypes: set[str] | None = None,
) -> CaptureResult:
    """Full capture pipeline for one transcript file."""
    cfg = config or load_brain_config(project_dir)
    review_project_dir = (
        project_dir
        if project_dir is not None
        else (db_path.parent.parent if db_path is not None else None)
    )
    if not cfg.capture.transcripts:
        return CaptureResult(
            session_id=session_id or transcript_path.stem,
            skipped=True,
            reason="capture.transcripts disabled",
            chunk_count=0,
            neuron_count=0,
            distill_mode=cfg.capture.distill_mode,
        )

    raw_bytes = transcript_path.read_bytes()
    fingerprint = transcript_fingerprint(raw_bytes)
    parsed = parse_transcript_text(
        raw_bytes.decode("utf-8"), transcript_path, session_id=session_id
    )
    resolved_db = db_path if db_path is not None else brain_db_path(project_dir)

    if db_path is None and project_dir is not None:
        migrate(db_path=resolved_db, run_integrity_check=False)
    elif db_path is not None:
        migrate(db_path=resolved_db, run_integrity_check=False)

    def duplicate_result() -> CaptureResult:
        logger.info("Skipping duplicate transcript fingerprint %s", fingerprint[:12])
        return CaptureResult(
            session_id=parsed.session_id,
            skipped=True,
            reason="duplicate fingerprint",
            chunk_count=0,
            neuron_count=0,
            distill_mode=cfg.capture.distill_mode,
        )

    conn = connect(resolved_db)
    try:
        if skip_duplicate and is_session_ingested(conn, fingerprint):
            return duplicate_result()

        stored_chunks = prepare_message_chunks(parsed)
        reuse_legacy_chunks(conn, stored_chunks)
        # Reuse accepted messages when processing a growing session. A newly
        # appended answer still needs the earlier question from the same turn.
        known_ids = set()
        if skip_duplicate:
            known_ids = {
                row[0]
                for row in conn.execute(
                    """SELECT c.id FROM session_chunks c
                       JOIN ingested_sessions s ON s.session_id = c.session_id
                       WHERE c.session_id = ? AND s.distill_mode = ?""",
                    (parsed.session_id, cfg.capture.distill_mode),
                )
            }
        rounds, round_chunk_ids = prepare_distill_rounds(parsed, stored_chunks, known_ids)

        adapter = get_distill_adapter(
            cfg,
            conn=conn,
            project_dir=review_project_dir,
            session_id=parsed.session_id,
        )
        distilled, distill_mode = distill_rounds_with_timeout(
            adapter,
            rounds,
            round_chunk_ids=round_chunk_ids,
            max_total=cfg.capture.max_auto_neurons_per_session,
            timeout_seconds=distill_timeout_seconds,
            config=cfg,
        )
        # Another process may have finished the same session during distillation.
        conn.execute("BEGIN IMMEDIATE")
        if skip_duplicate and is_session_ingested(conn, fingerprint):
            return duplicate_result()
        persist_message_chunks(conn, [c for c in stored_chunks if c.id not in known_ids])
        distilled = filter_distilled(
            distilled,
            max_count=cfg.capture.max_auto_neurons_per_session,
            seen_fingerprints=existing_neuron_fingerprints(conn, session_id=parsed.session_id),
        )

        neuron_count = 0
        neuron_ids: list[str] = []
        for item in distilled:
            if allowed_subtypes is not None and item.subtype not in allowed_subtypes:
                continue
            if not item.is_atomic():
                continue
            try:
                record = remember_neuron(
                    conn,
                    title=item.title,
                    content=item.body,
                    kind="memory",
                    subtype=item.subtype,
                    tags=item.tags,
                    source=f"capture:{distill_mode}",
                    session_id=parsed.session_id,
                    node_id=new_ulid(),
                    confidence=item.confidence,
                    semantic_enabled=cfg.semantic_enabled(),
                    compress=cfg.compression.write_time
                    and item.subtype not in {"decision", "rule"},
                    max_body_tokens=cfg.compression.max_body_tokens,
                )
            except RedactionBlockedError as exc:
                logger.warning("Skipped distilled neuron blocked by redaction: %s", exc)
                continue

            link_chunk_sources(conn, chunk_ids=item.chunk_ids, neuron_id=record.id)
            from brainkm.services.neuron_index import index_neuron_links

            index_neuron_links(
                conn,
                record.id,
                title=record.title,
                content=record.content,
                tags=item.tags,
                kind="memory",
            )
            if item.confidence < cfg.learning.auto_capture_confidence:
                enqueue_for_review(conn, record.id, project_dir=review_project_dir)
            neuron_ids.append(record.id)
            neuron_count += 1

        # Episodic digest for the session (one short "what happened" neuron).
        if neuron_count > 0:
            from brainkm.services.lifecycle import create_episode_neuron, insert_distilled_from_edge

            titles = []
            for nid in neuron_ids[:8]:
                row = conn.execute("SELECT title FROM nodes WHERE id = ?", (nid,)).fetchone()
                if row:
                    titles.append(row[0])
            episode = create_episode_neuron(
                conn,
                session_id=parsed.session_id,
                title=f"Episode: session {parsed.session_id[:12]}",
                content=(
                    f"Captured {neuron_count} neurons via {distill_mode}.\n"
                    + "\n".join(f"- {t}" for t in titles)
                ),
                source=f"capture_episode:{distill_mode}",
                confidence=0.55,
            )
            for nid in neuron_ids[:12]:
                insert_distilled_from_edge(conn, from_id=episode.id, to_id=nid)

        mark_session_ingested(
            conn,
            session_id=parsed.session_id,
            fingerprint=fingerprint,
            distill_mode=distill_mode,
            neuron_count=neuron_count,
        )
        if cfg.capture.auto_hygiene and neuron_count > 0:
            from brainkm.services.hygiene import purge_noisy_neurons

            purge_noisy_neurons(conn, dry_run=False, limit=100)
        if cfg.git.enabled and cfg.git.link_on_capture and neuron_count > 0:
            from brainkm.services.team import stamp_git_on_recent

            stamp_git_on_recent(
                conn,
                project_dir=review_project_dir,
                session_id=parsed.session_id,
            )
        if cfg.decay.consolidate_on_session_end and neuron_count > 0:
            from brainkm.services.consolidate import consolidate_neurons

            consolidate_neurons(conn, dry_run=False, limit=50)
        conn.commit()

        logger.info(
            "Captured session %s: %d chunks, %d neurons (%s)",
            parsed.session_id,
            len(stored_chunks),
            neuron_count,
            distill_mode,
        )
        return CaptureResult(
            session_id=parsed.session_id,
            skipped=False,
            reason=None,
            chunk_count=len(stored_chunks),
            neuron_count=neuron_count,
            distill_mode=distill_mode,
        )
    finally:
        conn.close()

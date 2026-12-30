"""Session capture pipeline — sanitize and distill before taking the writer lock."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from brainkm.adapters.distill import distill_rounds_with_timeout, get_distill_adapter
from brainkm.adapters.redaction import RedactionBlockedError
from brainkm.adapters.transcript_v1 import parse_transcript_text
from brainkm.db.capture_repository import (
    active_session_captures,
    known_chunks,
    persist_message_chunks,
)
from brainkm.db.capture_repository import is_session_ingested as is_session_ingested
from brainkm.db.capture_repository import mark_session_ingested as _mark_session_ingested
from brainkm.db.connection import connect
from brainkm.db.migrate import migrate
from brainkm.db.paths import brain_db_path
from brainkm.logging_config import get_logger
from brainkm.models.brain_config import BrainConfig
from brainkm.models.distill import CaptureResult, DistilledNeuron, ParsedTranscript, StoredChunk
from brainkm.models.neuron import NeuronRecord
from brainkm.services.audit import utc_now_iso
from brainkm.services.capture_lifecycle import apply_replacement, replacement_target, reuse_captures
from brainkm.services.chunks import (
    prepare_distill_rounds,
    prepare_message_chunks,
    reuse_legacy_chunks,
)
from brainkm.services.config_loader import load_brain_config
from brainkm.services.memory_writer import write_indexed_memory
from brainkm.services.quality import (
    existing_neuron_fingerprints,
    filter_distilled,
    passes_quality_gate,
)
from brainkm.services.review import enqueue_for_review

logger = get_logger("services.capture")


def transcript_fingerprint(raw_bytes: bytes) -> str:
    return hashlib.sha256(raw_bytes).hexdigest()


def mark_session_ingested(
    conn: sqlite3.Connection,
    *,
    session_id: str,
    fingerprint: str,
    distill_mode: str,
    neuron_count: int,
) -> None:
    _mark_session_ingested(
        conn,
        session_id=session_id,
        fingerprint=fingerprint,
        distill_mode=distill_mode,
        neuron_count=neuron_count,
        ingested_at=utc_now_iso(),
    )


def _prepare_and_distill(
    conn: sqlite3.Connection,
    parsed: ParsedTranscript,
    cfg: BrainConfig,
    *,
    skip_duplicate: bool,
    review_project_dir: Path | None,
    distill_timeout_seconds: int | None,
) -> tuple[list[StoredChunk], set[str], list[DistilledNeuron], str]:
    """Build provider input from sanitized messages before acquiring the writer lock."""
    stored_chunks = prepare_message_chunks(parsed)
    reuse_legacy_chunks(conn, stored_chunks)
    # Reuse accepted messages when processing a growing session. A newly
    # appended answer still needs the earlier question from the same turn.
    known_ids = (
        known_chunks(conn, parsed.session_id, cfg.capture.distill_mode) if skip_duplicate else set()
    )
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
    return stored_chunks, known_ids, distilled, distill_mode


def _store_memories(
    conn: sqlite3.Connection,
    cfg: BrainConfig,
    session_id: str,
    distilled: list[DistilledNeuron],
    distill_mode: str,
    allowed_subtypes: set[str] | None,
    review_project_dir: Path | None,
) -> tuple[int, list[NeuronRecord]]:
    """Return the active count and the subset safe to include in the episode."""
    eligible = [
        item
        for item in distilled
        if (allowed_subtypes is None or item.subtype in allowed_subtypes)
        and passes_quality_gate(item)
    ]
    distilled = filter_distilled(
        reuse_captures(conn, eligible),
        max_count=cfg.capture.max_auto_neurons_per_session,
        seen_fingerprints=existing_neuron_fingerprints(conn, session_id=session_id),
    )

    records: list[NeuronRecord] = []
    pending = 0
    active_ids = active_session_captures(conn, session_id) if distilled else set()
    for item in distilled:
        old = replacement_target(
            conn,
            item,
            session_id,
            distill_mode,
            cfg.learning.auto_capture_confidence,
            review_project_dir,
        )
        # The provider cap applies per call. Count earlier checkpoints under
        # the same writer lock, allowing an in-session correction at capacity.
        if len(active_ids) >= cfg.capture.max_auto_neurons_per_session and old not in active_ids:
            continue
        try:
            record, _ = write_indexed_memory(
                conn,
                config=cfg,
                title=item.title,
                content=item.body,
                kind="memory",
                subtype=item.subtype,
                tags=item.tags,
                source=f"capture:{distill_mode}",
                session_id=session_id,
                confidence=item.confidence,
                compress=cfg.compression.write_time and item.subtype not in {"decision", "rule"},
                chunk_ids=item.chunk_ids,
            )
        except RedactionBlockedError as exc:
            logger.warning("Skipped distilled neuron blocked by redaction: %s", exc)
            continue

        active_ids.add(record.id)
        if old:
            active_ids.discard(old)
            apply_replacement(conn, old, record)
            records = [prior for prior in records if prior.id != old]
        if item.confidence < cfg.learning.auto_capture_confidence:
            enqueue_for_review(conn, record.id, project_dir=review_project_dir)
            pending += 1
        else:
            records.append(record)
    return pending + len(records), records


def _store_episode(
    conn: sqlite3.Connection,
    session_id: str,
    records: list[NeuronRecord],
    distill_mode: str,
) -> None:
    from brainkm.services.lifecycle import create_episode_neuron, insert_distilled_from_edge

    titles = [record.title for record in records[:8]]
    episode = create_episode_neuron(
        conn,
        session_id=session_id,
        title=f"Episode: session {session_id[:12]}",
        content=(
            f"Captured {len(records)} neurons via {distill_mode}.\n"
            + "\n".join(f"- {t}" for t in titles)
        ),
        source=f"capture_episode:{distill_mode}",
        confidence=0.55,
    )
    for record in records[:12]:
        insert_distilled_from_edge(conn, from_id=episode.id, to_id=record.id)


def _maintain_session(
    conn: sqlite3.Connection,
    cfg: BrainConfig,
    session_id: str,
    review_project_dir: Path | None,
) -> None:
    if cfg.capture.auto_hygiene:
        from brainkm.services.hygiene import purge_noisy_neurons

        purge_noisy_neurons(conn, dry_run=False, limit=100)
    if cfg.git.enabled and cfg.git.link_on_capture:
        from brainkm.services.team import stamp_git_on_recent

        stamp_git_on_recent(
            conn,
            project_dir=review_project_dir,
            session_id=session_id,
        )
    if cfg.decay.consolidate_on_session_end:
        from brainkm.services.consolidate import consolidate_neurons

        consolidate_neurons(conn, dry_run=False, limit=50)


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

        stored_chunks, known_ids, distilled, distill_mode = _prepare_and_distill(
            conn,
            parsed,
            cfg,
            skip_duplicate=skip_duplicate,
            review_project_dir=review_project_dir,
            distill_timeout_seconds=distill_timeout_seconds,
        )
        # Another process may have finished the same session during distillation.
        conn.execute("BEGIN IMMEDIATE")
        if skip_duplicate and is_session_ingested(conn, fingerprint):
            return duplicate_result()
        persist_message_chunks(conn, [c for c in stored_chunks if c.id not in known_ids])
        neuron_count, records = _store_memories(
            conn,
            cfg,
            parsed.session_id,
            distilled,
            distill_mode,
            allowed_subtypes,
            review_project_dir,
        )
        if records:
            _store_episode(conn, parsed.session_id, records, distill_mode)
        mark_session_ingested(
            conn,
            session_id=parsed.session_id,
            fingerprint=fingerprint,
            distill_mode=distill_mode,
            neuron_count=neuron_count,
        )
        if neuron_count:
            _maintain_session(conn, cfg, parsed.session_id, review_project_dir)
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

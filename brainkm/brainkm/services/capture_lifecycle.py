"""Conservative evidence reuse and scoped updates for transcript capture."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from brainkm.adapters.capture_claims import parse_claim
from brainkm.db import capture_repository as repo
from brainkm.db.paths import brain_dir
from brainkm.models.distill import DistilledNeuron
from brainkm.models.neuron import NeuronRecord
from brainkm.services.chunks import link_chunk_sources
from brainkm.services.memory import forget_neuron, supersede_neuron


def reuse_captures(conn: sqlite3.Connection, items: list[DistilledNeuron]) -> list[DistilledNeuron]:
    """Preserve fresh evidence for exact repeats without reviving retired statements."""
    matches = {}
    for row in repo.matching_captures(conn, list({item.body for item in items})):
        matches.setdefault((row["subtype"], row["title"], row["content"]), row)
    fresh = {}
    for item in items:
        key = (item.subtype, item.title, item.body)
        row = matches.get(key)
        if row is not None:
            if row["valid_until"] is None:
                new = repo.unseen_sources(conn, row["id"], item.chunk_ids)
                if new:
                    link_chunk_sources(conn, chunk_ids=new, neuron_id=row["id"])
            continue
        if key in fresh:
            prior = fresh[key]
            prior.chunk_ids = list(dict.fromkeys([*prior.chunk_ids, *item.chunk_ids]))
        else:
            fresh[key] = item
    return list(fresh.values())


def replacement_target(
    conn: sqlite3.Connection,
    item: DistilledNeuron,
    session: str,
    mode: str,
    threshold: float,
    project: Path | None,
) -> str | None:
    if mode != "rules" or item.confidence < threshold or len(item.chunk_ids) != 1:
        return None
    change = parse_claim(item.body)
    if not change or change.subtype != item.subtype:
        return None
    old = change.previous
    if not old or old == change.value:
        return None
    if not repo.is_user_statement(conn, item.chunk_ids[0], session, item.body):
        return None

    candidates = []
    for row in repo.scoped_choices(conn, change.scope):
        choice = parse_claim(row["content"])
        if choice and choice.scope == change.scope:
            candidates.append((choice.value, row))
    if len(candidates) != 1:
        return None
    value, row = candidates[0]
    if (
        value != old
        or row["source"] != "capture:rules"
        or row["user_pinned"]
        or row["confidence"] >= 1
        or not row["user_confirmed"]
    ):
        return None
    if (brain_dir(project) / "pending" / f"{row['id']}.json").exists():
        return None
    return row["id"]


def apply_replacement(conn: sqlite3.Connection, old: str, replacement: NeuronRecord) -> None:
    supersede_neuron(conn, old, replacement=replacement, reasoning="Explicit user choice change")
    # Generated summaries embed old titles. Their underlying facts remain intact.
    for digest in repo.affected_digests(conn, old):
        forget_neuron(conn, digest, reason="Capture summary contains superseded choice")

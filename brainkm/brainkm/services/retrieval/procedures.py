"""Procedures for context pack."""

from __future__ import annotations

import sqlite3

from brainkm.services.budget import (
    BudgetLine,
    line_tokens,
    priority_for,
)
from brainkm.services.outbound import filter_outbound_text
from brainkm.services.retrieval.pack_precision import topic_terms


def _select_procedures_for_pack(
    conn: sqlite3.Connection,
    query: str,
    *,
    seed_refs: list[str] | None,
    seed_ids: list[str],
    ranked_ids: tuple[str, ...] = (),
) -> list[BudgetLine]:
    """Combine retrieved recipes with popular procedures, then score their visible steps."""
    from brainkm.services.compress import dedup_budget_lines

    overlap_blob = " ".join([query, *(seed_refs or [])])
    procedure_intent = _is_procedure_intent(query)
    linked: set[str] = set()
    if seed_ids:
        placeholders = ",".join("?" for _ in seed_ids)
        link_rows = conn.execute(
            f"""
            SELECT DISTINCT e.from_id
            FROM edges e JOIN nodes n ON n.id=e.from_id
            WHERE n.kind = 'procedure' AND n.valid_until IS NULL
              AND e.to_id IN ({placeholders})
              AND e.relationship IN ('spawned', 'distilled_from', 'about_file')
            """,
            tuple(seed_ids),
        ).fetchall()
        linked = {str(r[0]) for r in link_rows}

    # The most-used recipes need not include a new or rarely used match.
    candidates = tuple(dict.fromkeys((*ranked_ids[:20], *sorted(linked)[:20])))
    placeholders = ",".join("?" for _ in candidates) or "NULL"
    rows = conn.execute(
        f"""
        SELECT id, kind, subtype, title, content, token_count, path, use_count
        FROM nodes
        WHERE valid_until IS NULL AND kind = 'procedure'
        ORDER BY (id IN ({placeholders})) DESC, use_count DESC, updated_at DESC
        LIMIT ?
        """,
        (*candidates, 20 + len(candidates)),
    ).fetchall()

    # Intent markers alone must never retrieve an unrelated workflow.
    topics = topic_terms(overlap_blob) - {"step", "steps", "procedure", "workflow", "usually"}
    named_matches: set[str] = set()
    scored: list[BudgetLine] = []
    for row in rows:
        cleaned = filter_outbound_text(row["title"] or "", row["content"], require_noise_gate=True)
        if cleaned is None:
            continue
        # Score on title + tool steps only — ignore "Related context:" tails
        # (evergreen rules made Write→Shell match Antigravity/redaction queries).
        title_overlap = len(topics & topic_terms(cleaned.title))
        body_head = (cleaned.content or "").split("Related context:", 1)[0]
        body_overlap = len(topics & topic_terms(body_head))
        overlap = max(title_overlap, body_overlap)
        is_linked = row["id"] in linked
        if not is_linked and not overlap:
            continue
        # A named recipe can be stored as a tool_chain. Match distinct title
        # terms, never the common "Read → Write" sequence or its context tail.
        named = "→" not in cleaned.title and "->" not in cleaned.title and title_overlap >= 2
        if named:
            named_matches.add(row["id"])
        if row["subtype"] == "tool_chain" and not (procedure_intent or named):
            continue
        use_count = float(row["use_count"] or 0)
        score = float(overlap) * 10.0 + min(use_count, 50.0) * 0.01
        if is_linked:
            score += 5.0
        if procedure_intent and title_overlap:
            score += 3.0
        scored.append(
            BudgetLine(
                node_id=row["id"],
                kind=row["kind"],
                subtype=row["subtype"],
                title=cleaned.title,
                content=cleaned.content or "",
                tokens=line_tokens(cleaned.title, cleaned.content),
                priority=priority_for(row["kind"], row["subtype"]),
                score=score,
            )
        )

    if named_matches:
        relevant = named_matches | linked
        scored = [line for line in scored if line.node_id in relevant]

    # Prefer higher score when deduping near-duplicates.
    scored.sort(key=lambda line: (-line.score, line.priority))
    # One procedure per normalized title (collapses Write→Shell clones).
    by_title: list[BudgetLine] = []
    seen_titles: set[str] = set()
    for line in scored:
        key = " ".join((line.title or "").casefold().split())
        if key in seen_titles:
            continue
        seen_titles.add(key)
        by_title.append(line)
    scored = by_title
    # Invert priority temporarily so dedup keeps highest-score first:
    # dedup_budget_lines sorts by (priority, -tokens) — give best score lowest priority int.
    for idx, line in enumerate(scored):
        scored[idx] = BudgetLine(
            node_id=line.node_id,
            kind=line.kind,
            subtype=line.subtype,
            title=line.title,
            content=line.content,
            tokens=line.tokens,
            priority=idx,
            score=line.score,
        )
    deduped = dedup_budget_lines(scored, use_embeddings=False)
    # Restore procedure priority for budget channel.
    # Procedure-intent queries: promote tool_chains so they survive hard_cap
    # (default priority 6 loses to decision/rule 0–2).
    restored = [
        BudgetLine(
            node_id=line.node_id,
            kind=line.kind,
            subtype=line.subtype,
            title=line.title,
            content=line.content,
            tokens=line.tokens,
            priority=(
                1
                if procedure_intent and line.subtype == "tool_chain"
                else priority_for(line.kind, line.subtype)
            ),
            score=line.score,
        )
        for line in deduped
    ]
    restored.sort(key=lambda line: (-line.score, line.priority))

    workflows = [line for line in restored if line.subtype == "workflow"]
    tool_chains = [line for line in restored if line.subtype == "tool_chain"]
    other = [line for line in restored if line.subtype not in {"workflow", "tool_chain"}]

    kept: list[BudgetLine] = []
    kept.extend(workflows[:2])
    remaining = 5 - len(kept)
    # Generic tool chains: keep at most one unless the query is procedure-shaped.
    tc_cap = 2 if procedure_intent else 1
    tc_kept = 0
    for line in tool_chains + other:
        if remaining <= 0:
            break
        if line.subtype == "tool_chain":
            if tc_kept >= tc_cap:
                continue
            tc_kept += 1
        kept.append(line)
        remaining -= 1
    return kept


def _is_procedure_intent(query: str) -> bool:
    text = (query or "").casefold()
    needles = (
        "tool chain",
        "toolchain",
        "tool_chain",
        "procedure",
        "steps to",
        "workflow",
        "usually use",
        "after write",
        "after edit",
        "what tools",
    )
    return any(n in text for n in needles)

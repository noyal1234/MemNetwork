"""Procedures for context pack."""

from __future__ import annotations

import sqlite3

from brainkm.services.budget import (
    BudgetLine,
    line_tokens,
    priority_for,
)
from brainkm.services.outbound import filter_outbound_text
from brainkm.services.search import (
    count_token_overlap,
    query_tokens,
)


def _select_procedures_for_pack(
    conn: sqlite3.Connection,
    query: str,
    *,
    seed_refs: list[str] | None,
    seed_ids: list[str],
) -> list[BudgetLine]:
    """Fetch ≤20 procedures, score by overlap, dedup, fill workflow then tool_chain."""
    from brainkm.services.compress import dedup_budget_lines

    overlap_blob = " ".join([query, *(seed_refs or [])])
    tokens = query_tokens(overlap_blob)
    procedure_intent = _is_procedure_intent(query)
    rows = conn.execute(
        """
        SELECT id, kind, subtype, title, content, token_count, path, use_count
        FROM nodes
        WHERE valid_until IS NULL AND kind = 'procedure'
        ORDER BY use_count DESC, updated_at DESC
        LIMIT 20
        """
    ).fetchall()

    linked: set[str] = set()
    if seed_ids:
        placeholders = ",".join("?" for _ in seed_ids)
        link_rows = conn.execute(
            f"""
            SELECT DISTINCT e.from_id
            FROM edges e
            WHERE e.to_id IN ({placeholders})
              AND e.relationship IN ('spawned', 'distilled_from', 'about_file')
            """,
            tuple(seed_ids),
        ).fetchall()
        linked = {str(r[0]) for r in link_rows}

    scored: list[BudgetLine] = []
    for row in rows:
        cleaned = filter_outbound_text(row["title"] or "", row["content"], require_noise_gate=True)
        if cleaned is None:
            continue
        # Score on title + tool steps only — ignore "Related context:" tails
        # (evergreen rules made Write→Shell match Antigravity/redaction queries).
        title_overlap = count_token_overlap(tokens, cleaned.title or "")
        body_head = (cleaned.content or "").split("Related context:", 1)[0]
        body_overlap = count_token_overlap(tokens, body_head)
        overlap = max(title_overlap, body_overlap)
        is_linked = row["id"] in linked
        if overlap < 1 and not is_linked and not procedure_intent:
            continue
        # Auto-learned tool_chains ("Bash → Write") describe the agent's own
        # keystrokes, not the project. They earned a procedures slot on nearly
        # every pack via incidental token overlap; require an explicit
        # procedure-shaped query before spending the slot on them.
        if row["subtype"] == "tool_chain" and not procedure_intent:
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
        "workflow",
        "usually use",
        "after write",
        "after edit",
        "what tools",
    )
    return any(n in text for n in needles)

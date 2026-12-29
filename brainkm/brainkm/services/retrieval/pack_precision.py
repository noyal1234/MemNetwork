"""Prune weak memory matches from bounded packs without changing recall rankings."""

from __future__ import annotations

import re

from brainkm.services.budget import BudgetLine
from brainkm.services.retrieval.seeds import _STOPWORDS

_REFERENCE_TAIL = re.compile(r"\b(?:related (?:terms|keywords|context)|tags|see also):", re.I)
_WORD = re.compile(r"[^\W_]+")
_GENERIC = (_STOPWORDS - {"import", "imports"}) | {"current", "default", "now"}


def primary_text(body: str) -> str:
    """Exclude trailing references when checking support for a query."""
    marker = _REFERENCE_TAIL.search(body)
    return body[: marker.start()] if marker else body


def topic_terms(text: str) -> set[str]:
    # Match identifier components and simple plurals, including session vs sessions.
    return {
        word.removesuffix("s") if len(word) > 4 and not word.endswith("ss") else word
        for word in _WORD.findall(text.casefold())
        if len(word) > 1 and word not in _GENERIC
    }


def _title_matches(title: str, terms: set[str], identifiers: set[str]) -> set[str]:
    # Distinct identifiers may refer to different documents. A joined query
    # word can also appear as adjacent words in the title (auto sync).
    words = _WORD.findall(title.casefold())
    matches = terms & topic_terms(title)
    matches.update(a + b for a, b in zip(words, words[1:]) if a + b in terms)
    return matches | identifiers.intersection(words)


def focus_memories(lines: list[BudgetLine], query: str, *, protected: set[str]) -> list[BudgetLine]:
    """Keep direct evidence, explicit seeds and strong non-lexical matches."""
    if len(lines) < 2:
        return lines
    terms = topic_terms(query)
    if len(terms) < 2:
        return lines
    best = max(line.score for line in lines)
    # A complete multi-word title is stronger evidence than incidental
    # co-occurrence. Otherwise use the best observed coverage as the scale
    # so verbose or paraphrased queries do not require matching every word.
    identifiers = {
        word.casefold()
        for word in _WORD.findall(query)
        if len(word) >= 4 and re.search(r"[a-z][A-Z]", word)
    }
    titles = {line.node_id: _title_matches(line.title, terms, identifiers) for line in lines}
    matches = {
        line.node_id: titles[line.node_id] | (terms & topic_terms(primary_text(line.content or "")))
        for line in lines
    }
    overlaps = [len(matches[line.node_id]) for line in lines]
    required = max(2, max(overlaps) // 2)
    exact_title = len(terms) >= 3 and any(
        line.title.strip().casefold() == query.strip().casefold() for line in lines
    )
    if exact_title:
        required = len(terms) // 2 + 1

    def named(line: BudgetLine) -> bool:
        title = titles[line.node_id]
        return len(title) >= 2 or bool(identifiers & title)

    candidates = [
        line
        for line, overlap in zip(lines, overlaps, strict=True)
        if line.node_id in protected
        or overlap >= required
        or (not exact_title and (line.score >= best * 0.5 or named(line)))
    ]
    # Avoid filling a focused answer with weaker repetitions of the same
    # terms. Keep separate subjects, history, and genuinely close alternatives.
    if len(candidates) < 2 or re.search(
        r"\b(?:compare|versus|vs|between|history|sessions|evolve|timeline|list|all)\b", query, re.I
    ):
        return candidates
    leader = max(candidates, key=lambda item: item.score)
    covered = matches[leader.node_id]
    leader_title = titles[leader.node_id]
    kept = []
    for line in candidates:
        if line is leader or line.node_id in protected:
            kept.append(line)
            continue
        matched = matches[line.node_id]
        if not matched and len(covered) >= 2 and _REFERENCE_TAIL.search(line.content or ""):
            continue
        new_terms = matched - covered
        independent = named(line) and bool(titles[line.node_id] - leader_title)
        if (
            line.score >= leader.score * 0.8
            or independent
            or (new_terms and len(matched) >= 2 and line.score >= leader.score * 0.4)
        ):
            kept.append(line)
    return kept

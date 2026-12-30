"""Prune weak memory matches from bounded packs without changing recall rankings."""

from __future__ import annotations

import re

from brainkm.services.budget import BudgetLine
from brainkm.services.retrieval.lexical import canonical_topic
from brainkm.services.retrieval.seeds import _STOPWORDS

_REFERENCE_TAIL = re.compile(r"\b(?:related (?:terms|keywords|context)|tags|see also):", re.I)
_WORD = re.compile(r"[^\W_]+")
_GENERIC = (_STOPWORDS - {"import", "imports"}) | {"current", "default", "now"}


def is_keyword_list(query: str) -> bool:
    return "?" not in query and not re.match(
        r"^(what|when|how|which|why|where|who|should|are|is|can)\b", query.strip(), re.I
    )


def primary_text(body: str) -> str:
    """Exclude trailing references when checking support for a query."""
    marker = _REFERENCE_TAIL.search(body)
    return body[: marker.start()] if marker else body


def topic_terms(text: str) -> set[str]:
    # Match identifier components and simple plurals, including session vs sessions.
    return {
        canonical_topic(
            word.removesuffix("s") if len(word) > 4 and not word.endswith("ss") else word
        )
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
    # A list of topics or a named transition can span multiple documents.
    keyword_list = is_keyword_list(query)
    # A secondary record may be the only evidence for an explicitly
    # requested symbol. Protect its best occurrence, excluding reference tails.
    symbols = set(re.findall(r"\b[a-z]\w*_\w+\b", query.casefold())) if keyword_list else set()
    if symbols:
        protected = protected.copy()
        for item in sorted(candidates, key=lambda line: -line.score):
            text = f"{item.title} {primary_text(item.content or '')}"
            found = symbols.intersection(re.findall(r"\w+", text.casefold()))
            if found:
                protected.add(item.node_id)
                symbols.difference_update(found)
            if not symbols:
                break
    kept = []
    for line in candidates:
        # Session excerpts with similar terms can refer to different events.
        # Keep the initial overlap gate but avoid pruning these a second time.
        if line is leader or line.node_id in protected or line.subtype == "context":
            kept.append(line)
            continue
        matched = matches[line.node_id]
        if not matched and len(covered) >= 2 and _REFERENCE_TAIL.search(line.content or ""):
            continue
        new_terms = matched - covered
        independent = named(line) and bool(titles[line.node_id] - leader_title)
        # A precise label such as "Storage: access keys" can add evidence
        # even when a high-ranking policy also mentions the same phrase.
        qualifier = topic_terms(line.title.partition(":")[2])
        if independent and (
            (keyword_list and not _REFERENCE_TAIL.search(line.content or ""))
            or (len(qualifier) >= 2 and qualifier <= terms)
        ):
            kept.append(line)
            continue
        # With a direct answer, keep complementary evidence rather than
        # requests for the same answer or incidental repeated keywords.
        if leader.subtype in {"decision", "rule"} and line.subtype in {"fact", "error"}:
            if not independent and line.score < leader.score * 0.8:
                continue
        if (
            line.score >= leader.score * 0.9
            or (independent and (line.score >= leader.score * 0.5 or bool(identifiers & matched)))
            or (new_terms and len(matched) >= 2 and line.score >= leader.score * 0.65)
        ):
            kept.append(line)
    return kept


# Time/count cues describe the question but rarely identify its subject.
_CONVERSATION_FILLER = frozenset(
    "name first last time many total number long much day week year month ago recent "
    "recently past next new old since hour minute date".split()
)
_SPEAKER = re.compile(
    r"^(?:\[(user|assistant|system|tool)\]|(user|assistant|system|tool):)[ \t]*", re.I | re.M
)


def _turn_overlap(body: str, terms: set[str]) -> tuple[int, int] | None:
    """Count distinct subject terms in user turns and in the whole dialogue."""
    speakers = list(_SPEAKER.finditer(body))
    user = set()
    combined = set()
    roles = set()
    for i, marker in enumerate(speakers):
        role = (marker[1] or marker[2]).casefold()
        if role not in {"user", "assistant"}:
            continue
        roles.add(role)
        end = speakers[i + 1].start() if i + 1 < len(speakers) else len(body)
        shared = terms & topic_terms(body[marker.end() : end])
        combined.update(shared)
        if role == "user":
            user.update(shared)
    return (len(user), len(combined)) if len(roles) == 2 else None


def focus_transcripts(
    lines: list[BudgetLine], query: str, bodies: dict[str, str], *, protected: set[str]
) -> list[BudgetLine]:
    """Remove weak dialogue matches before budgeting, using sanitized full turns.

    Scores alone cannot distinguish related sessions. Require a substantial
    support gap too, and keep independent user evidence and explicit seeds.
    """
    if len(lines) < 2 or lines[0].node_id not in bodies or lines[0].score <= 0:
        return lines
    terms = topic_terms(query) - _CONVERSATION_FILLER
    if len(terms) < 2:
        return lines
    leader = lines[0]
    support = _turn_overlap(bodies[leader.node_id], terms)
    if not support:
        return lines
    user, total = support
    if user < 2 and total < 3:
        return lines
    kept = [leader]
    for line in lines[1:]:
        body = bodies.get(line.node_id)
        if not body or line.node_id in protected or line.score >= leader.score * 0.85:
            kept.append(line)
            continue
        other = _turn_overlap(body, terms)
        if other is not None:
            other_user, other_total = other
            weak = total >= 3 and other_total < total and line.score < leader.score * (2 / 3)
            if other_user < 2 and (user - other_user >= 2 or weak):
                continue
        kept.append(line)
    return kept

"""Speaker-aware evidence for indexed conversation histories."""

from __future__ import annotations

import re
import sqlite3
from typing import TYPE_CHECKING

from brainkm.db.dialogue_repository import has_long_archive
from brainkm.services.retrieval.pack_precision import (
    _CONVERSATION_FILLER,
    _SPEAKER,
    topic_terms,
)

if TYPE_CHECKING:
    from brainkm.services.budget import BudgetLine
    from brainkm.services.search import RankedNode

_FILLER = _CONVERSATION_FILLER | set(
    "ve ll re been want think give advice suggest help recommend tips suggestion looking "
    "thinking recommendation would got like having bit really any some have upcoming idea".split()
)
_ADVICE = re.compile(
    r"\b(?:recommend\w*|suggest\w*|advice|tips|ideas|what should i|do you think)\b", re.I
)
_PERSONAL = re.compile(r"\b(?:my|i|me|mine)\b", re.I)
_PRIVATE = re.compile(
    r"\b(?:passwords?|passphrases?|wi-?fi|secrets?|credentials?|api.keys?|private.keys?)\b", re.I
)


def subject(query: str) -> set[str]:
    return topic_terms(query) - _FILLER


def personal(query: str) -> bool:
    return bool(_PERSONAL.search(query) and not _PRIVATE.search(query))


def asks_advice(query: str) -> bool:
    return bool(_ADVICE.search(query))


def turns(body: str) -> list[tuple[str, str]]:
    parts = _SPEAKER.split(body)
    return [
        ((a or b).lower(), text.strip())
        for a, b, text in zip(parts[1::3], parts[2::3], parts[3::3], strict=True)
    ]


def user_terms(body: str) -> set[str]:
    return subject(" ".join(text for role, text in turns(body) if role == "user"))


def excerpt(body: str, query: str) -> str | None:
    """Prefer a single complete passage with topical support."""
    terms = subject(query)
    if not terms or not _SPEAKER.match(body):
        return None
    best = 0
    result = None
    for role, text in turns(body):
        if role not in {"user", "assistant"}:
            continue
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
            if not sentence or len(sentence) > 220:
                continue
            hits = len(terms & topic_terms(sentence))
            score = hits * 3 + int(role == "user") - int(sentence.endswith("?"))
            if hits and score > best:
                result = f"[{role}] {sentence}"
                best = score
    return result


_TEMPORAL = re.compile(
    r"\b(?:days?|years?|weeks?|months?|ago|first|order|earlier|later|"
    r"since|between|before|after|how long|when|yesterday|last)\b",
    re.I,
)
_PAST = re.compile(
    r"\b(?:last|ago|recently|yesterday|bought|went|started|just|attended|got|visited|met|"
    r"had|took|spent|did|was|came|saw|made|\w+ed)\b",
    re.I,
)
_FIRST_PERSON = re.compile(r"\b(?:i|my|we|our|me)\b", re.I)


def _event_overlap(body: str, terms: set[str], *, past: bool = True) -> int:
    return max(
        (
            len(subject(sentence) & terms)
            for role, text in turns(body)
            if role == "user"
            for sentence in re.split(r"(?<=[.!?])\s+|\n+", text)
            if not sentence.endswith("?")
            and (not past or _PAST.search(sentence))
            and _FIRST_PERSON.search(sentence)
        ),
        default=0,
    )


def direct_accounts(bodies: dict[str, str], query: str) -> set[str]:
    """Retain distinct first-hand accounts for aggregation questions."""
    if asks_advice(query):
        return set()
    counting = re.search(r"\b(?:how many|how much|total|different|list|all)\b", query, re.I)
    if not counting:
        return set()
    terms = subject(query)
    duration = re.search(r"\b(?:days?|weeks?|months?|years?|hours?)\b", query, re.I)
    if duration:
        return set()
    return {
        key
        for key, body in bodies.items()
        if _event_overlap(body, terms, past=False) >= 2 or _event_overlap(body, terms)
    }


def select(
    lines: list[BudgetLine], bodies: dict[str, str], query: str, protected: set[str]
) -> list[BudgetLine]:
    """Use focused personal preferences or first-hand event descriptions."""
    if not lines or any(line.node_id not in bodies for line in lines):
        return lines
    terms = subject(query)
    if not terms or not all(_SPEAKER.match(bodies[line.node_id]) for line in lines):
        return lines
    if asks_advice(query):
        # Normalize by the breadth of user vocabulary. Long, multi-topic
        # conversations otherwise dominate specific recommendations.
        weights = {}
        supported = set()
        for line in lines:
            body = bodies[line.node_id]
            user = user_terms(body)
            overlap = len(terms & user)
            if overlap or len(terms & subject(body)) >= 2:
                supported.add(line.node_id)
            weights[line.node_id] = line.score * (1 + overlap / 5) / max(10, len(user)) ** 0.5
        best = max(weights.values())
        close = [line for line in lines if weights[line.node_id] >= best * 0.75]
        if not any(line.node_id in supported for line in close):
            return [line for line in lines if line.node_id in protected]
        return [line for line in lines if line in close or line.node_id in protected]
    if _TEMPORAL.search(query) and not re.search(
        r"\b(?:mentioned|you|your|in total|how many times)\b", query, re.I
    ):
        # In explicit comparisons the alternatives carry more information
        # than the shared event description ("who moved first, A or B?").
        choice = re.search(r"\b(?:first|earlier|later|last)\b(.+\bor\b.+)", query, re.I)
        if choice:
            options = subject(choice[1])
            matches = {line.node_id for line in lines if options & user_terms(bodies[line.node_id])}
            if matches:
                lines = [line for line in lines if line.node_id in matches | protected]
        events = {line.node_id: _event_overlap(bodies[line.node_id], terms) for line in lines}
        best_event = max(events.values())
        strong = sum(value >= 2 for value in events.values())
        if best_event >= 2:
            required = 2 if strong >= 2 or best_event >= 3 else 1
            if (
                best_event >= 3
                and re.search(r"\bago\b", query, re.I)
                and not re.search(r"\b(?:between|before|after|or|order)\b", query, re.I)
            ):
                required = best_event
            return [
                line
                for line in lines
                if events[line.node_id] >= required or line.node_id in protected
            ]
        if (
            best_event
            and re.search(
                r"\b(?:days?|weeks?|months?|years?|ago|when|last|yesterday)\b", query, re.I
            )
            and re.search(r"^(?:who|what|when|which|how many)\b", query, re.I)
            and not re.search(r"\b(?:order|sequence)\b", query, re.I)
        ):
            support = {
                line.node_id: len(terms & user_terms(bodies[line.node_id])) for line in lines
            }
            if max(support.values()) == 1:
                return [
                    line for line in lines if support[line.node_id] or line.node_id in protected
                ]
    return lines


def unsupported_request(query: str, nodes: list[RankedNode]) -> bool:
    """Distinguish a matching project topic from the requested attribute."""
    checks = (
        (
            r"\b(?:rollout|release|launch|delivery|due) date\b",
            r"\b(?:date|scheduled|due|launch|rollout|release|tomorrow|today|\d{4})\b",
        ),
        (
            r"\b(?:monthly|annual|yearly|weekly) (?:[\w-]+ ){0,3}(?:budget|cost|price)\b",
            r"\b(?:budget|cost|price|spend|usd|eur|dollars?)\b|[$€£]",
        ),
        (
            r"^who\b.*\b(?:approv\w*|appoint\w*|responsible|assigned)\b",
            r"\b(?:approv\w*|appoint\w*|responsible|assign\w*|owner|reviewer|lead)\b|@\w+",
        ),
    )
    for pattern, evidence in checks:
        if re.search(pattern, query, re.I):
            return not any(re.search(evidence, f"{n.title} {n.content or ''}", re.I) for n in nodes)
    return False


def normalize_turns(body: str) -> str:
    """Canonicalize mixed speaker delimiters in structured histories only."""
    if not body.startswith("[user]") or "\n[assistant]" not in body:
        return body
    return re.sub(r"^(user|assistant):[ \t]*", r"[\1] ", body, flags=re.M)


def advice_subjects(query: str) -> set[str]:
    if not asks_advice(query):
        return set()
    return {
        word.casefold()
        for word in re.findall(r"\b(?:current|new|my favorite)\s+([a-z]{4,})\b", query, re.I)
    } & subject(query)


def related_subjects(query: str) -> set[str]:
    """Extract the subject of an explicit qualifier such as 'work-related'."""
    return {word.casefold() for word in re.findall(r"\b([a-z]{3,})-related\b", query, re.I)}


def specific_accounts(bodies: dict[str, str], query: str) -> set[str]:
    """Keep a named alternative or subject even if a long introduction hides it."""
    if not bodies or not personal(query) or re.search(r"\b(?:you|your)\b", query, re.I):
        return set()
    anchors = {w.casefold() for w in re.findall(r"\b[A-Z][a-z]{2,}\b", query[1:])} & subject(query)
    if not asks_advice(query):
        anchors = set()
    anchors.update(related_subjects(query))
    anchors.update(advice_subjects(query))
    if re.search(r"\b(?:order|sequence)\b", query, re.I):
        anchors |= subject(query) - {
            "order",
            "sequence",
            "took",
            "three",
            "two",
            "four",
            "five",
            "earliest",
            "latest",
        }
    terms = subject(query)
    # Strong matches spread across turns can be invisible in the opening
    # summary. Keep them through the early filters before refining the pack.
    detailed = len(terms) >= 3 and not asks_advice(query)
    if not anchors and not detailed:
        return set()
    result = set()
    for key, body in bodies.items():
        if not _SPEAKER.match(body):
            continue
        user = user_terms(body)
        if anchors & user or (detailed and len(terms & user) >= 3):
            result.add(key)
    return result


def refine(
    lines: list[BudgetLine], bodies: dict[str, str], query: str, protected: set[str]
) -> list[BudgetLine]:
    """Prefer direct testimony over unrelated assistant text on personal lookups."""
    if (
        not lines
        or not personal(query)
        or asks_advice(query)
        or re.search(r"\b(?:you|your)\b", query, re.I)
        or not all(_SPEAKER.match(bodies.get(line.node_id, "")) for line in lines)
    ):
        return lines
    terms = subject(query)
    if not terms:
        return lines
    support = {line.node_id: len(terms & user_terms(bodies[line.node_id])) for line in lines}
    best = max(support.values())
    qualified = related_subjects(query)
    if qualified and not re.search(r"\b(?:how many|all|total)\b", query, re.I):
        matching = {k for k, v in bodies.items() if qualified & user_terms(v)}
        if any(line.node_id in matching for line in lines):
            return [line for line in lines if line.node_id in protected | matching]
    if re.search(r"\b(?:mentioned|order|sequence|before|after|between|first|last)\b", query, re.I):
        return lines
    if best >= 2:
        # One shared word is weak evidence when another speaker turn covers
        # three or more terms. Preserve independent two-term accounts.
        if re.search(r"\b(?:total|or|more than|how much more)\b", query, re.I):
            return lines
        minimum = min(best - 1, 2)
        if re.search(r"^(?:what color|where did|what type|how long is)\b", query, re.I):
            minimum = 2
        return [
            line for line in lines if line.node_id in protected or support[line.node_id] >= minimum
        ]
    if _TEMPORAL.search(query):
        return lines
    if not best and len(lines) == 1 and len(terms) >= 2:
        line = lines[0]
        if line.node_id not in protected and len(terms & subject(bodies[line.node_id])) < 2:
            return []
    relevant = [
        line for line in lines if line.node_id in protected or terms & subject(bodies[line.node_id])
    ]
    return relevant or lines


OPENING_CHARS = 4000  # Keep synchronized with migration 014.
_OPENING_INTENT = re.compile(
    r"\b(?:previous chat|previous conversation|you|your|mentioned|order|last|ago|"
    r"total|different|all|or)\b",
    re.I,
)


def prefer_opening(conn: sqlite3.Connection, query: str) -> bool:
    """Prefer the initial topic over later tangents on advice and comparison queries."""
    return bool((asks_advice(query) or _OPENING_INTENT.search(query)) and has_long_archive(conn))

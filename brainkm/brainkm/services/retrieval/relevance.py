"""Query evidence shared by ranking and bounded pack selection."""

from __future__ import annotations

import re
from dataclasses import dataclass

from brainkm.services.retrieval.lexical import query_tokens
from brainkm.services.retrieval.pack_precision import is_keyword_list, primary_text, topic_terms

_CODE_TYPES = {
    "function": ("function", "method"),
    "method": ("function", "method"),
    "class": ("class",),
    "symbol": ("function", "method", "class", "symbol"),
}
_CODE = re.compile(
    r"^(?:(?:which|what|find|locate|show) (?:the )?)?(function|method|class|symbol)\b"
)
_REPORT = re.compile(
    r"^(?:incident|bug|issue|problem|symptom|alert|pager|request|goal|design thread"
    r"|ask|rfc|question)\s*:|^need\s|^.{0,80}\b(?:refused|blocked|deferred)\b.{0,160}\buntil\b",
    re.I,
)
_RESOLUTION = re.compile(
    r"\b(?:fixed|resolved|solution|workaround|use|must|should|avoid|because|instead)\b", re.I
)
_HISTORY = re.compile(
    r"\b(?:evolve|evolved|previously|history|replaced|pivot|picked|pick|agreed|decided)\b"
)
_CHANGE = re.compile(
    r"\b(?:pivoted|agreed|replaced|migrated|switched|decided|adopted|enforced)\b", re.I
)
_TECHNICAL = re.compile(r"[a-z][A-Z]|[a-zA-Z]\d|\w_\w")
_STEPS = re.compile(
    r"\b(?:procedure|workflow|steps to|how (?:to|do we))\b|"
    r"^(?:share|configure|set up|install|deploy|migrate)\b"
)


@dataclass(frozen=True)
class QueryEvidence:
    text: str
    terms: set[str]
    code_types: tuple[str, ...]
    subject: str
    seeks_answer: bool
    history: bool
    steps: bool

    @classmethod
    def parse(cls, query: str) -> QueryEvidence:
        text = query.strip().casefold()
        code = _CODE.match(text)
        question = not is_keyword_list(text)
        subject = ""
        # In a keyword list a named component is more specific than attributes
        # shared by many records. Never promote a name on a lone partial match.
        words = re.findall(r"\w+", query)[:20]
        if not question and len(words) >= 3:
            subject = next((w.casefold() for w in words if _TECHNICAL.search(w)), "")
        return cls(
            text,
            topic_terms(text),
            _CODE_TYPES[code[1]] if code else (),
            subject,
            question
            and not re.search(
                r"\b(?:incident|bug|issue|problem|symptom|alert|failure|happened|reported)\b", text
            ),
            bool(_HISTORY.search(text)),
            bool(_STEPS.search(text)),
        )

    def unresolved(self, subtype: str | None, body: str) -> bool:
        return bool(
            (self.seeks_answer or self.steps or self.code_types)
            and subtype in {"fact", "context"}
            and _REPORT.match(body)
            and not _RESOLUTION.search(body)
        )

    def factor(
        self, kind: str, subtype: str | None, title: str, body: str, *, direct: bool, linked: bool
    ) -> float:
        if not self.text:
            return 1.0
        if direct and self.text == title.strip().casefold():
            return 4.0
        if kind == "code" and subtype in self.code_types and (direct or linked):
            return 2.0
        if kind == "procedure" and self.steps and (direct or linked):
            if len((self.terms - {"procedure", "workflow", "step"}) & topic_terms(title)) >= 2:
                return 12.0 if direct else 3.0
        if kind != "memory" or not (direct or linked):
            return 1.0
        if direct and self.unresolved(subtype, body):
            return 0.5
        main = primary_text(body)
        # Prefer documented transitions and operating policies to summaries
        # when the question names the changed subject or asks for its history.
        if subtype in {"decision", "rule"} and (self.history or self.seeks_answer):
            terms = self.terms & topic_terms(title + " " + main)
            if len(terms) >= 2:
                if _CHANGE.search(main):
                    return 12.0 if self.history else 6.0
                if subtype == "rule" and re.search(r"\bpolicy:", main, re.I):
                    return 12.0 if self.history else 4.0
            if self.history and terms and _CHANGE.search(main):
                return 2.5
        if not self.seeks_answer and not self.history and not self.subject and len(self.terms) >= 3:
            # Qualified titles distinguish a named option from its default.
            subject = topic_terms(title.partition(":")[2])
            if subject and subject <= self.terms:
                if topic_terms(title) <= self.terms or len(subject) >= 2:
                    return 4.0
        if not direct:
            return 1.0
        if self.subject and self.subject in query_tokens(title):
            if len(self.terms & topic_terms(f"{title} {body}")) >= 2:
                return 3.0
        # Keywords in cross-references help discovery but are weak evidence
        # that the record itself answers the question.
        if main != body and len(self.terms) >= 2:
            primary = topic_terms(f"{title} {main}")
            if len(primary & self.terms) < 2:
                return 0.5
        return 1.0

"""Literal choices and setting changes supported by the offline capture rules."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Claim:
    scope: str
    value: str
    previous: str | None
    subtype: str


_NAME = r"[\w][\w.+/-]*"
_CHOICE = re.compile(
    rf"(?:we|i) (?:chose|decided to use|(?:switched|migrated) from (?P<old>{_NAME}) to)"
    rf" (?P<value>{_NAME})(?: instead of (?P<alternative>{_NAME}))?"
    rf" for (?P<scope>[\w][\w /-]{{2,100}})\.?",
    re.I,
)
_SETTING = r"(?P<scope>[\w][\w /-]{1,80} (?:timeout|limit|ttl|retention|budget))"
_AMOUNT = r"\d+(?:\.\d+)? (?:ms|seconds?|minutes?|hours?|days?|tokens?|attempts?|requests?)"
_CURRENT = re.compile(rf"the {_SETTING} is (?P<value>{_AMOUNT})\.?", re.I)
_CHANGED = re.compile(
    rf"(?:we|i) changed the {_SETTING} from (?P<old>{_AMOUNT}) to (?P<value>{_AMOUNT})\.?",
    re.I,
)


def parse_claim(text: str) -> Claim | None:
    """Reject compound or ambiguous updates rather than guess at a predecessor."""
    choice = _CHOICE.fullmatch(text)
    if choice and not (choice["old"] and choice["alternative"]):
        return Claim(
            choice["scope"], choice["value"], choice["old"] or choice["alternative"], "decision"
        )
    setting = _CURRENT.fullmatch(text) or _CHANGED.fullmatch(text)
    if setting:
        return Claim(setting["scope"], setting["value"], setting.groupdict().get("old"), "fact")
    return None

"""Stored neuron returned by memory operations."""

from dataclasses import dataclass


@dataclass(frozen=True)
class NeuronRecord:
    id: str
    kind: str
    subtype: str | None
    title: str
    content: str | None
    valid_from: str
    valid_until: str | None
    session_id: str | None

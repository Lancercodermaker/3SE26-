"""Canonical trace normalization for context-sequence parity assertions.

Provides:
  - ContextEvent: a normalized, comparable context event
  - canonical(): strips nondeterministic fields to produce a canonical trace
  - diff_traces(): compares two canonical traces and reports first divergence
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass
class ContextEvent:
    """A single normalized context event in a trace.

    All fields are semantic — no timestamps, no source identifiers.
    Two ContextEvent instances with the same field values are equal.
    """

    event_id: str
    phase: str
    game_progress: int
    radar_level: int
    key_mutable: bool = False
    referee_online: bool = False
    key: Optional[str] = None
    key_sent: bool = False


def canonical(trace: List[Dict[str, Any]]) -> List[ContextEvent]:
    """Normalize a trace by stripping nondeterministic fields.

    Only semantic fields (event_id, phase, game_progress, radar_level,
    key_mutable, referee_online, key, key_sent) survive. Unknown keys
    (timestamps, source identifiers, etc.) are silently ignored.

    Args:
        trace: List of raw context dicts — may contain extra fields.

    Returns:
        List of ContextEvent with only deterministic, comparable fields.
    """
    events: List[ContextEvent] = []
    for entry in trace:
        event = ContextEvent(
            event_id=entry.get("event_id", ""),
            phase=entry.get("phase", ""),
            game_progress=entry.get("game_progress", 0),
            radar_level=entry.get("radar_level", 0),
            key_mutable=entry.get("key_mutable", False),
            referee_online=entry.get("referee_online", False),
            key=entry.get("key"),
            key_sent=entry.get("key_sent", False),
        )
        events.append(event)
    return events


def diff_traces(
    expected: List[ContextEvent], actual: List[ContextEvent]
) -> Optional[str]:
    """Compare two canonical traces element-by-element.

    Returns None if the traces are identical, or a human-readable
    message describing the first divergence.

    Args:
        expected: The reference (expected) trace.
        actual: The trace under test.

    Returns:
        None if identical, or a diff message string for the first mismatch.
    """
    max_len = max(len(expected), len(actual))
    for i in range(max_len):
        # Length mismatch — extra event in actual
        if i >= len(expected):
            return (
                f"Extra event at index {i}: {actual[i]}\n"
                f"  context (i-1): {actual[i-1] if i > 0 else 'N/A'}"
            )
        # Length mismatch — missing event in actual
        if i >= len(actual):
            return (
                f"Missing event at index {i}: expected {expected[i]}\n"
                f"  context (i-1): {expected[i-1] if i > 0 else 'N/A'}"
            )
        # Field-level divergence
        if expected[i] != actual[i]:
            return (
                f"Divergence at index {i}:\n"
                f"  expected: {expected[i]}\n"
                f"  actual:   {actual[i]}\n"
                f"  context (i-1): {expected[i-1] if i > 0 else 'N/A'}\n"
                f"  context (i+1): {expected[i+1] if i + 1 < len(expected) else 'N/A'}"
            )
    return None  # Identical

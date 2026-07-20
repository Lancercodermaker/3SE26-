"""Canonical match scenario model for referee match lifecycle events.

Models the referee match lifecycle as a sequence of timestamped events,
each carrying the full game state expected at that point in time.

Phase flow (from design spec section 5):
    offline → serial online → pregame_self_check (L3, ~5s) → L3→L1 reset →
    pregame_ready → countdown → in_match (game_progress=4) → ended

In-match key flow:
    L1+K1 → decode+send type-2 → referee accepts, promotes to L2+K2 →
    clear K1 → decode+verify K2 → referee accepts, promotes to L3+K3 →
    clear K1/K2 → match ends
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


class Phase(str, Enum):
    """Referee match lifecycle phases in canonical order."""

    offline = "offline"
    pregame_self_check = "pregame_self_check"
    pregame_ready = "pregame_ready"
    in_match = "in_match"
    ended = "ended"


# Canonical phase ordering for forward-progress validation
_PHASE_ORDER: Dict[Phase, int] = {p: i for i, p in enumerate(Phase)}


@dataclass
class MatchEvent:
    """A single event in the referee match timeline.

    Attributes:
        id: Unique event identifier within the scenario.
        at_ms: Logical timestamp in milliseconds from scenario start.
        phase: Current match lifecycle phase.
        game_progress: Referee game progress (0=not started, 1=preparation,
                       2=self-check, 3=countdown, 4=in-match, 5=settlement).
        radar_level: Radar interference level (0=offline, 1=L1, 2=L2, 3=L3).
        key_mutable: Whether the referee allows key mutation (0x020E bit 5).
        referee_online: Whether the referee serial connection is active.
        key: Optional 6-character alphanumeric key to publish at this event.
        expected_context: Dict of expected radar context fields for assertion.
        expected_key_send_count: Expected number of key-send operations.
        forbidden_key_send: If True, sending a key at this event is prohibited.
    """

    id: str
    at_ms: int
    phase: Phase
    game_progress: int
    radar_level: int
    key_mutable: bool
    referee_online: bool
    key: Optional[str] = None
    expected_context: Dict[str, Any] = field(default_factory=dict)
    expected_key_send_count: int = 0
    forbidden_key_send: bool = False


@dataclass
class Scenario:
    """A validated referee match scenario loaded from YAML."""

    events: List[MatchEvent]
    source_path: Optional[Path] = None

    # ── Factory methods ────────────────────────────────────────────────

    @classmethod
    def load(cls, path: Path) -> Scenario:
        """Load and validate a scenario from a YAML file."""
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or "events" not in raw:
            raise ValueError(f"Scenario YAML must contain an 'events' key: {path}")
        scenario = cls.from_dict(raw)
        scenario.source_path = path
        return scenario

    @classmethod
    def from_dict(cls, raw: dict) -> Scenario:
        """Build and validate a Scenario from a raw dict."""
        events = []
        for entry in raw["events"]:
            events.append(
                MatchEvent(
                    id=entry["id"],
                    at_ms=entry["at_ms"],
                    phase=Phase(entry["phase"]),
                    game_progress=entry["game_progress"],
                    radar_level=entry["radar_level"],
                    key_mutable=entry["key_mutable"],
                    referee_online=entry["referee_online"],
                    key=entry.get("key"),
                    expected_context=entry.get("expected_context", {}),
                    expected_key_send_count=entry.get("expected_key_send_count", 0),
                    forbidden_key_send=entry.get("forbidden_key_send", False),
                )
            )

        scenario = cls(events=events)
        scenario._validate()
        return scenario

    # ── Validation ─────────────────────────────────────────────────────

    def _validate(self) -> None:
        """Run all validation rules. Raises ValueError on failure."""
        if not self.events:
            raise ValueError("Scenario must have at least one event")
        self._validate_monotonic_time()
        self._validate_phase_ordering()
        self._validate_scenario_ends_properly()
        self._validate_pregame_l3_to_l1_reset()
        self._validate_in_match_game_progress()
        self._validate_key_mutable_during_pregame()
        self._validate_key_format()
        self._validate_level_key_progression()
        self._validate_duplicate_ids()

    def _validate_monotonic_time(self) -> None:
        """at_ms must be non-decreasing (strictly increasing encouraged)."""
        for i in range(1, len(self.events)):
            if self.events[i].at_ms < self.events[i - 1].at_ms:
                raise ValueError(
                    f"Event '{self.events[i].id}' at_ms={self.events[i].at_ms} "
                    f"comes after event '{self.events[i - 1].id}' "
                    f"at_ms={self.events[i - 1].at_ms} — time must be non-decreasing"
                )

    def _validate_phase_ordering(self) -> None:
        """Phase transitions must be forward-only in lifecycle order,
        except 'ended' → 'offline' is allowed for match resets."""
        prev_idx = -1
        for e in self.events:
            idx = _PHASE_ORDER[e.phase]
            if idx < prev_idx:
                # Allow reset: ended → offline
                if prev_idx == _PHASE_ORDER[Phase.ended] and idx == _PHASE_ORDER[Phase.offline]:
                    pass
                else:
                    raise ValueError(
                        f"Event '{e.id}' has phase '{e.phase.value}' which is "
                        f"before the previous phase index {prev_idx} — "
                        f"phase must only move forward (ended→offline reset allowed)"
                    )
            prev_idx = idx

    def _validate_pregame_l3_to_l1_reset(self) -> None:
        """pregame_self_check with L3 must transition to L1 if scenario continues past pregame."""
        l3_check_events = [
            e for e in self.events
            if e.phase == Phase.pregame_self_check and e.radar_level == 3
        ]
        if not l3_check_events:
            return  # No L3 self-check

        # Find the last pregame_self_check+L3 event
        last_l3 = l3_check_events[-1]
        last_l3_idx = self.events.index(last_l3)

        # Check if scenario continues past pregame_self_check into pregame_ready or in_match
        has_post_pregame = any(
            e.phase in (Phase.pregame_ready, Phase.in_match)
            for e in self.events[last_l3_idx + 1:]
        )

        if not has_post_pregame:
            return  # Scenario ends or goes directly to ended; L3→L1 not required

        # There must be an L1 event after the last L3 pregame_self_check
        found_reset = False
        for e in self.events[last_l3_idx + 1:]:
            if e.radar_level == 1 and e.phase != Phase.offline:
                found_reset = True
                break

        if not found_reset:
            raise ValueError(
                "pregame_self_check L3 must transition to L1 (radar_level 3→1 reset), "
                "but no L1 event found after the last L3 pregame_self_check event"
            )

    def _validate_in_match_game_progress(self) -> None:
        """in_match must have game_progress == 4."""
        for e in self.events:
            if e.phase == Phase.in_match and e.game_progress != 4:
                raise ValueError(
                    f"Event '{e.id}' has phase=in_match but game_progress={e.game_progress}, "
                    f"expected 4"
                )

    def _validate_key_mutable_during_pregame(self) -> None:
        """key_mutable must be false during pregame phases."""
        pregame_phases = {Phase.offline, Phase.pregame_self_check, Phase.pregame_ready}
        for e in self.events:
            if e.phase in pregame_phases and e.key_mutable:
                raise ValueError(
                    f"Event '{e.id}' has phase='{e.phase.value}' but key_mutable=True — "
                    f"key_mutable must be false during pregame phases"
                )

    def _validate_key_format(self) -> None:
        """If key is provided, it must be exactly 6 alphanumeric chars."""
        for e in self.events:
            if e.key is not None:
                if len(e.key) != 6:
                    raise ValueError(
                        f"Event '{e.id}' key='{e.key}' has length {len(e.key)}, "
                        f"expected exactly 6 characters"
                    )
                if not e.key.isalnum():
                    raise ValueError(
                        f"Event '{e.id}' key='{e.key}' is not alphanumeric"
                    )

    def _validate_level_key_progression(self) -> None:
        """L1/K1→L2/K2→L3/K3 must appear in order during in_match."""
        in_match = [e for e in self.events if e.phase == Phase.in_match]
        levels_with_keys = []
        for e in in_match:
            if e.key and e.radar_level not in levels_with_keys:
                levels_with_keys.append(e.radar_level)

        # Check that levels appear in order 1→2→3 (if present)
        if len(levels_with_keys) >= 2:
            for i in range(len(levels_with_keys) - 1):
                if levels_with_keys[i] > levels_with_keys[i + 1]:
                    raise ValueError(
                        f"In-match key progression out of order: "
                        f"L{levels_with_keys[i]} before L{levels_with_keys[i + 1]}"
                    )

    def _validate_duplicate_ids(self) -> None:
        """No duplicate event IDs."""
        seen = set()
        for e in self.events:
            if e.id in seen:
                raise ValueError(f"Duplicate event ID: '{e.id}'")
            seen.add(e.id)

    def _validate_scenario_ends_properly(self) -> None:
        """Scenario must end with the 'ended' phase."""
        if self.events[-1].phase != Phase.ended:
            raise ValueError(
                f"Scenario must end with 'ended' phase, "
                f"but last event '{self.events[-1].id}' has phase '{self.events[-1].phase.value}'"
            )

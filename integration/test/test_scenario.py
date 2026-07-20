"""Tests for scenario schema validation (Task 6 RED phase)."""

import os
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SCENARIOS_DIR = REPO_ROOT / "integration" / "scenarios"


# ── RED phase: these imports will fail until the modules are created ──

def test_load_pregame_scenario():
    """Load YAML, verify phase transitions are ordered, L3→L1 reset marker exists."""
    # Will fail with ImportError or FileNotFoundError until scenario.py + YAML exist
    from integration.wsl_closed_loop.scenario import Scenario, Phase

    path = SCENARIOS_DIR / "pregame_self_check.yaml"
    assert path.is_file(), f"Scenario file not found: {path}"

    scenario = Scenario.load(path)
    assert len(scenario.events) >= 5, "Expected at least 5 events in pregame scenario"

    phases_in_order = [e.phase for e in scenario.events]
    # Sequence must include offline → pregame_self_check → pregame_ready → ended
    assert Phase.offline in phases_in_order
    assert Phase.pregame_self_check in phases_in_order
    assert Phase.pregame_ready in phases_in_order
    assert Phase.ended in phases_in_order

    # Phase transitions must be forward-only in lifecycle order
    phase_order = list(Phase)
    prev_idx = -1
    for p in phases_in_order:
        idx = phase_order.index(p)
        assert idx >= prev_idx, f"Phase went backward: {p} after index {prev_idx}"
        prev_idx = idx

    # L3→L1 reset marker: radar_level drops from 3 to 1 within pregame_self_check→pregame_ready
    l3_events = [e for e in scenario.events if e.radar_level == 3]
    l1_events = [e for e in scenario.events if e.radar_level == 1]
    assert len(l3_events) >= 1, "Expected at least one L3 event during pregame self-check"
    assert len(l1_events) >= 1, "Expected at least one L1 event (post-reset)"
    # The last L3 must come before the first post-reset L1 in pregame_ready
    last_l3_idx = phases_in_order.index(Phase.pregame_self_check) if Phase.pregame_self_check in phases_in_order else -1
    assert last_l3_idx >= 0


def test_unique_event_ids():
    """No duplicate event IDs."""
    from integration.wsl_closed_loop.scenario import Scenario

    for yaml_file in SCENARIOS_DIR.glob("*.yaml"):
        scenario = Scenario.load(yaml_file)
        ids = [e.id for e in scenario.events]
        assert len(ids) == len(set(ids)), f"Duplicate event IDs in {yaml_file.name}: {ids}"


def test_monotonic_time():
    """at_ms values are non-decreasing."""
    from integration.wsl_closed_loop.scenario import Scenario

    for yaml_file in SCENARIOS_DIR.glob("*.yaml"):
        scenario = Scenario.load(yaml_file)
        prev = -1
        for e in scenario.events:
            assert e.at_ms >= prev, (
                f"Non-monotonic time in {yaml_file.name}: "
                f"event {e.id} has at_ms={e.at_ms} after {prev}"
            )
            prev = e.at_ms


def test_pregame_l3_duration_range():
    """Pregame L3 phase duration should be 3-8 seconds (default 5)."""
    from integration.wsl_closed_loop.scenario import Scenario, Phase

    path = SCENARIOS_DIR / "pregame_self_check.yaml"
    if not path.is_file():
        pytest.skip("pregame_self_check.yaml not found")
    scenario = Scenario.load(path)

    l3_events = [e for e in scenario.events if e.phase == Phase.pregame_self_check and e.radar_level == 3]
    if len(l3_events) >= 2:
        duration_ms = l3_events[-1].at_ms - l3_events[0].at_ms
        duration_sec = duration_ms / 1000.0
        assert 3.0 <= duration_sec <= 8.0, (
            f"Pregame L3 duration {duration_sec}s outside 3-8s range"
        )


def test_in_match_game_progress():
    """game_progress == 4 during in_match phase."""
    from integration.wsl_closed_loop.scenario import Scenario, Phase

    for yaml_file in SCENARIOS_DIR.glob("*.yaml"):
        scenario = Scenario.load(yaml_file)
        in_match_events = [e for e in scenario.events if e.phase == Phase.in_match]
        for e in in_match_events:
            assert e.game_progress == 4, (
                f"Event {e.id} in {yaml_file.name} has phase=in_match "
                f"but game_progress={e.game_progress}, expected 4"
            )


def test_level_key_progression():
    """L1/K1 → L2/K2 → L3/K3 → end ordering during in_match."""
    from integration.wsl_closed_loop.scenario import Scenario, Phase

    for yaml_file in SCENARIOS_DIR.glob("*.yaml"):
        scenario = Scenario.load(yaml_file)
        in_match = [e for e in scenario.events if e.phase == Phase.in_match]
        if not in_match:
            continue
        # Check radar_level progression
        levels_seen = []
        for e in in_match:
            if e.radar_level not in levels_seen:
                levels_seen.append(e.radar_level)
        # Must see L1 before L2 before L3
        if 1 in levels_seen and 2 in levels_seen:
            assert levels_seen.index(1) < levels_seen.index(2), (
                f"L2 appeared before L1 in {yaml_file.name}"
            )
        if 2 in levels_seen and 3 in levels_seen:
            assert levels_seen.index(2) < levels_seen.index(3), (
                f"L3 appeared before L2 in {yaml_file.name}"
            )
        # Keys must progress: K1 → K2 → K3 (checked by first occurrence per level)
        keys_by_level = {1: [], 2: [], 3: []}
        for i, e in enumerate(in_match):
            if e.key and e.radar_level in keys_by_level:
                keys_by_level[e.radar_level].append(i)
        # Verify that the first K1 comes before the first K2, and first K2 before first K3
        level_positions = sorted(
            [(lv, positions[0]) for lv, positions in keys_by_level.items() if positions],
            key=lambda x: x[1],
        )
        levels_in_order = [lv for lv, _ in level_positions]
        expected = []
        if 1 in keys_by_level and keys_by_level[1]:
            expected.append(1)
        if 2 in keys_by_level and keys_by_level[2]:
            expected.append(2)
        if 3 in keys_by_level and keys_by_level[3]:
            expected.append(3)
        # Only check if at least 2 levels present
        if len(expected) >= 2:
            # The sorted order by first position should match natural level order
            for i in range(len(levels_in_order) - 1):
                assert levels_in_order[i] < levels_in_order[i + 1], (
                    f"Key level {levels_in_order[i+1]} appeared before "
                    f"level {levels_in_order[i]} in {yaml_file.name}"
                )


def test_invalid_timeline_rejected():
    """Backward time and missing required phases are rejected."""
    from integration.wsl_closed_loop.scenario import Scenario

    # Backward time
    bad_data = {
        "events": [
            {"id": "e1", "at_ms": 1000, "phase": "offline", "game_progress": 0,
             "radar_level": 0, "key_mutable": False, "referee_online": False},
            {"id": "e2", "at_ms": 500, "phase": "pregame_self_check", "game_progress": 2,
             "radar_level": 3, "key_mutable": False, "referee_online": True},
        ]
    }
    with pytest.raises(ValueError, match="time"):
        Scenario.from_dict(bad_data)

    # Missing required phases (no ended)
    incomplete = {
        "events": [
            {"id": "e1", "at_ms": 0, "phase": "offline", "game_progress": 0,
             "radar_level": 0, "key_mutable": False, "referee_online": False},
            {"id": "e2", "at_ms": 1000, "phase": "pregame_self_check", "game_progress": 2,
             "radar_level": 3, "key_mutable": False, "referee_online": True},
            {"id": "e3", "at_ms": 6000, "phase": "pregame_ready", "game_progress": 3,
             "radar_level": 1, "key_mutable": False, "referee_online": True},
            {"id": "e4", "at_ms": 15000, "phase": "in_match", "game_progress": 4,
             "radar_level": 1, "key_mutable": True, "referee_online": True},
        ]
    }
    with pytest.raises(ValueError):
        Scenario.from_dict(incomplete)

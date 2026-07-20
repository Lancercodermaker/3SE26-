"""Tests for context trace parity (Task 9 — canonical normalization and diff)."""

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCENARIOS_DIR = REPO_ROOT / "integration" / "scenarios"


# ── Canonical normalization ──────────────────────────────────────────

def test_canonical_trace_normalization():
    """Same logical state produces same canonical form regardless of timestamps."""
    from integration.wsl_closed_loop.context_trace import canonical

    trace_a = [
        {"event_id": "ev1", "phase": "in_match", "game_progress": 4,
         "radar_level": 1, "key_mutable": True, "referee_online": True,
         "key": "K1K1K1", "key_sent": True, "stamp_ns": 123456789},
        {"event_id": "ev2", "phase": "in_match", "game_progress": 4,
         "radar_level": 2, "key_mutable": True, "referee_online": True,
         "key": "K2K2K2", "key_sent": True, "stamp_ns": 987654321},
    ]

    trace_b = [
        {"event_id": "ev1", "phase": "in_match", "game_progress": 4,
         "radar_level": 1, "key_mutable": True, "referee_online": True,
         "key": "K1K1K1", "key_sent": True, "stamp_ns": 111111111},
        {"event_id": "ev2", "phase": "in_match", "game_progress": 4,
         "radar_level": 2, "key_mutable": True, "referee_online": True,
         "key": "K2K2K2", "key_sent": True, "stamp_ns": 999999999},
    ]

    can_a = canonical(trace_a)
    can_b = canonical(trace_b)
    assert can_a == can_b, (
        f"Same logical state should normalize to same canonical form\n"
        f"  got a: {can_a}\n"
        f"  got b: {can_b}"
    )


def test_canonical_strips_extra_fields():
    """canonical() ignores unknown keys — only semantic fields survive."""
    from integration.wsl_closed_loop.context_trace import canonical, ContextEvent

    raw = [
        {"event_id": "x", "phase": "ended", "game_progress": 5,
         "radar_level": 0, "key_mutable": False, "referee_online": False,
         "key": None, "key_sent": False,
         "extra_garbage": "should_be_ignored",
         "another_field": 42},
    ]
    result = canonical(raw)
    assert result == [
        ContextEvent(event_id="x", phase="ended", game_progress=5,
                     radar_level=0, key_mutable=False, referee_online=False,
                     key=None, key_sent=False),
    ]


# ── Parity across simulator runs ─────────────────────────────────────

def test_pregame_scenario_parity():
    """Pregame scenario produces deterministic trace."""
    from integration.wsl_closed_loop.scenario import Scenario
    from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator

    path = SCENARIOS_DIR / "pregame_self_check.yaml"
    scenario = Scenario.load(path)

    sim1 = RadarContractSimulator(scenario)
    trace1 = sim1.run()

    sim2 = RadarContractSimulator(scenario)
    trace2 = sim2.run()

    assert len(trace1) == len(trace2), "Same scenario should produce same number of events"
    for i, (e1, e2) in enumerate(zip(trace1, trace2)):
        assert e1 == e2, f"Divergence at index {i}: {e1} != {e2}"


def test_compressed_match_parity():
    """Compressed match produces deterministic trace with K1/K2/K3."""
    from integration.wsl_closed_loop.scenario import Scenario
    from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator

    path = SCENARIOS_DIR / "compressed_full_match.yaml"
    scenario = Scenario.load(path)

    sim1 = RadarContractSimulator(scenario)
    trace1 = sim1.run()
    jam1 = sim1.get_jam_codes()

    sim2 = RadarContractSimulator(scenario)
    trace2 = sim2.run()
    jam2 = sim2.get_jam_codes()

    # Traces identical
    assert len(trace1) == len(trace2)
    for i, (e1, e2) in enumerate(zip(trace1, trace2)):
        assert e1 == e2, f"Divergence at index {i}: {e1} != {e2}"

    # Jam codes identical
    assert len(jam1) == len(jam2) == 3, f"Expected 3 JamCodes, got {len(jam1)} and {len(jam2)}"
    assert jam1 == jam2

    # Verify K1, K2, K3 in order
    assert jam1[0].level == 1
    assert "".join(chr(k) for k in jam1[0].key) == "K1K1K1"
    assert jam1[1].level == 2
    assert "".join(chr(k) for k in jam1[1].key) == "K2K2K2"
    assert jam1[2].level == 3
    assert "".join(chr(k) for k in jam1[2].key) == "K3K3K3"


def test_multi_match_parity():
    """Multi-match produces consistent traces across cycles."""
    from integration.wsl_closed_loop.scenario import Scenario
    from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator

    path = SCENARIOS_DIR / "multi_match_stability.yaml"
    scenario = Scenario.load(path)

    sim1 = RadarContractSimulator(scenario)
    trace1 = sim1.run()
    jam1 = sim1.get_jam_codes()

    sim2 = RadarContractSimulator(scenario)
    trace2 = sim2.run()
    jam2 = sim2.get_jam_codes()

    assert trace1 == trace2, "Multi-match traces should be deterministic"
    assert jam1 == jam2, "Jam codes should be deterministic"

    # Should have 3 cycles × 3 keys = 9 JamCodes
    assert len(jam1) == 9, f"Expected 9 JamCodes (3 cycles × 3 keys), got {len(jam1)}"

    # Verify key progression per cycle (3 cycles)
    for cycle in range(3):
        base = cycle * 3
        assert jam1[base + 0].level == 1
        assert jam1[base + 1].level == 2
        assert jam1[base + 2].level == 3


# ── Diff reporting ────────────────────────────────────────────────────

def test_diff_reports_first_divergence():
    """Mismatched traces report first different event."""
    from integration.wsl_closed_loop.context_trace import ContextEvent, diff_traces

    expected = [
        ContextEvent(event_id="ev1", phase="in_match", game_progress=4,
                     radar_level=1, key_mutable=True, referee_online=True,
                     key="K1K1K1", key_sent=True),
        ContextEvent(event_id="ev2", phase="in_match", game_progress=4,
                     radar_level=2, key_mutable=True, referee_online=True,
                     key="K2K2K2", key_sent=True),
    ]
    actual = [
        ContextEvent(event_id="ev1", phase="in_match", game_progress=4,
                     radar_level=1, key_mutable=True, referee_online=True,
                     key="K1K1K1", key_sent=True),
        ContextEvent(event_id="ev2", phase="in_match", game_progress=4,
                     radar_level=3, key_mutable=True, referee_online=True,
                     key="K2K2K2", key_sent=True),
    ]

    diff = diff_traces(expected, actual)
    assert diff is not None, "Should detect divergence"
    assert "index 1" in diff, f"Should report divergence at index 1, got: {diff}"


def test_diff_extra_event():
    """Extra event in actual trace is reported."""
    from integration.wsl_closed_loop.context_trace import ContextEvent, diff_traces

    expected = [
        ContextEvent(event_id="ev1", phase="offline", game_progress=0,
                     radar_level=0, key_mutable=False, referee_online=False),
    ]
    actual = [
        ContextEvent(event_id="ev1", phase="offline", game_progress=0,
                     radar_level=0, key_mutable=False, referee_online=False),
        ContextEvent(event_id="ev2", phase="pregame_self_check", game_progress=1,
                     radar_level=3, key_mutable=False, referee_online=True),
    ]
    diff = diff_traces(expected, actual)
    assert diff is not None
    assert "Extra" in diff, f"Should report extra event, got: {diff}"


def test_diff_missing_event():
    """Missing event in actual trace is reported."""
    from integration.wsl_closed_loop.context_trace import ContextEvent, diff_traces

    expected = [
        ContextEvent(event_id="ev1", phase="offline", game_progress=0,
                     radar_level=0, key_mutable=False, referee_online=False),
        ContextEvent(event_id="ev2", phase="pregame_self_check", game_progress=1,
                     radar_level=3, key_mutable=False, referee_online=True),
    ]
    actual = [
        ContextEvent(event_id="ev1", phase="offline", game_progress=0,
                     radar_level=0, key_mutable=False, referee_online=False),
    ]
    diff = diff_traces(expected, actual)
    assert diff is not None
    assert "Missing" in diff, f"Should report missing event, got: {diff}"


def test_diff_identical_traces_return_none():
    """Identical traces return None."""
    from integration.wsl_closed_loop.context_trace import ContextEvent, diff_traces

    trace = [
        ContextEvent(event_id="ev1", phase="in_match", game_progress=4,
                     radar_level=1, key_mutable=True, referee_online=True,
                     key="K1K1K1", key_sent=True),
    ]
    result = diff_traces(trace, trace)
    assert result is None, f"Identical traces should return None, got: {result}"

"""Tests for RadarContractSimulator (Task 9 — contract simulation path)."""

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCENARIOS_DIR = REPO_ROOT / "integration" / "scenarios"


# ── Basic event production ────────────────────────────────────────────

def test_simulator_reads_scenario_and_produces_events():
    """Load compressed match scenario, simulator produces one event per scenario event."""
    from integration.wsl_closed_loop.scenario import Scenario
    from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator

    path = SCENARIOS_DIR / "compressed_full_match.yaml"
    scenario = Scenario.load(path)
    sim = RadarContractSimulator(scenario)
    trace = sim.run()
    assert len(trace) == len(scenario.events), (
        f"Expected {len(scenario.events)} events, got {len(trace)}"
    )


def test_simulator_event_ids_match():
    """Each trace event carries the scenario event ID."""
    from integration.wsl_closed_loop.scenario import Scenario
    from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator

    path = SCENARIOS_DIR / "compressed_full_match.yaml"
    scenario = Scenario.load(path)
    sim = RadarContractSimulator(scenario)
    trace = sim.run()

    for i, event in enumerate(scenario.events):
        assert trace[i].event_id == event.id, (
            f"Trace event {i} has id '{trace[i].event_id}', expected '{event.id}'"
        )


# ── JamCode lifecycle ─────────────────────────────────────────────────

def test_simulator_pregame_has_zero_jamcode():
    """During pregame_self_check phase, zero JamCode expected."""
    from integration.wsl_closed_loop.scenario import Scenario
    from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator

    path = SCENARIOS_DIR / "pregame_self_check.yaml"
    scenario = Scenario.load(path)
    sim = RadarContractSimulator(scenario)
    sim.run()
    jam_codes = sim.get_jam_codes()
    assert len(jam_codes) == 0, (
        f"Pregame scenario should produce zero JamCodes, got {len(jam_codes)}"
    )


def test_simulator_in_match_produces_jamcode():
    """During in_match phase with key, JamCode expected."""
    from integration.wsl_closed_loop.scenario import Scenario
    from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator

    path = SCENARIOS_DIR / "compressed_full_match.yaml"
    scenario = Scenario.load(path)
    sim = RadarContractSimulator(scenario)
    trace = sim.run()
    jam_codes = sim.get_jam_codes()

    # K1, K2, K3 should each produce one JamCode
    assert len(jam_codes) == 3, (
        f"Compressed match should produce 3 JamCodes (K1, K2, K3), got {len(jam_codes)}"
    )

    # Verify each JamCode has the expected level and key
    assert jam_codes[0].level == 1
    assert "".join(chr(k) for k in jam_codes[0].key) == "K1K1K1"
    assert jam_codes[1].level == 2
    assert "".join(chr(k) for k in jam_codes[1].key) == "K2K2K2"
    assert jam_codes[2].level == 3
    assert "".join(chr(k) for k in jam_codes[2].key) == "K3K3K3"

    # Verify trace has key_sent=True on key events
    key_events = [e for e in trace if e.key_sent]
    assert len(key_events) == 3


def test_simulator_post_end_zero_jamcode():
    """After ended phase, zero JamCode (no further keys)."""
    from integration.wsl_closed_loop.scenario import Scenario
    from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator

    path = SCENARIOS_DIR / "compressed_full_match.yaml"
    scenario = Scenario.load(path)
    sim = RadarContractSimulator(scenario)
    trace = sim.run()

    # The last event should be ended and not produce JamCode
    last = trace[-1]
    assert last.phase == "ended"
    assert not last.key_sent, "Last event (ended) should not have key_sent=True"


def test_simulator_forbidden_key_send_blocked():
    """Events with forbidden_key_send=True reject keys."""
    from integration.wsl_closed_loop.scenario import Scenario
    from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator

    path = SCENARIOS_DIR / "pregame_self_check.yaml"
    scenario = Scenario.load(path)
    sim = RadarContractSimulator(scenario)
    trace = sim.run()
    jam_codes = sim.get_jam_codes()

    assert len(jam_codes) == 0, (
        "All pregame events have forbidden_key_send=true, should produce zero JamCodes"
    )

    # Verify no event has key_sent=True
    assert all(not e.key_sent for e in trace), "No event should have key_sent=True"


# ── Context field propagation ─────────────────────────────────────────

def test_simulator_context_fields_propagated():
    """Each trace event carries the correct context fields from the scenario."""
    from integration.wsl_closed_loop.scenario import Scenario
    from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator

    path = SCENARIOS_DIR / "compressed_full_match.yaml"
    scenario = Scenario.load(path)
    sim = RadarContractSimulator(scenario)
    trace = sim.run()

    for i, event in enumerate(scenario.events):
        te = trace[i]
        assert te.phase == event.phase.value, (
            f"Event {event.id}: phase mismatch {te.phase} != {event.phase.value}"
        )
        assert te.game_progress == event.game_progress, (
            f"Event {event.id}: game_progress mismatch"
        )
        assert te.radar_level == event.radar_level, (
            f"Event {event.id}: radar_level mismatch"
        )
        assert te.key_mutable == event.key_mutable, (
            f"Event {event.id}: key_mutable mismatch"
        )
        assert te.referee_online == event.referee_online, (
            f"Event {event.id}: referee_online mismatch"
        )
        assert te.key == event.key, (
            f"Event {event.id}: key mismatch {te.key} != {event.key}"
        )

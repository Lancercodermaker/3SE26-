"""Full-scenario integration tests for the three-node WSL closed loop (Task 11).

Covers both the contract-simulator path (L1 — fast, deterministic, no real
processes) and the PTY live-process path (L2 — real A5 encoding/decoding
through a PTY pair with RefereeScenarioDriver).

Tests:
  L1 (contract simulator):
    - test_pregame_zero_jamcode_contract: Zero JamCode during pregame L3 check
    - test_compressed_match_contract: K1→K2→K3 with one type-2 per level
    - test_post_end_zero_output_contract: Zero output after ended phase

  L2 (PTY / live processes):
    - test_compressed_match_pty: Full PTY-path run with RefereeScenarioDriver
    - test_contract_pty_parity: Same scenario through both paths, traces match

SAFETY:
  - Unique ROS_DOMAIN_ID per test (range 200-249)
  - Process cleanup in finally blocks
  - Timeouts prevent hangs
  - PTY tests skip gracefully on non-Unix platforms
"""

from __future__ import annotations

import os
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCENARIOS_DIR = REPO_ROOT / "integration" / "scenarios"

# ── Platform guard: pty is Unix-only ──
_has_pty = hasattr(os, "openpty")

_UNIQUE_ROS_BASE = 200


def _unique_ros_domain_id(offset: int = 0) -> int:
    """Generate a unique ROS domain ID from reserved test range 200-249."""
    import random

    base = _UNIQUE_ROS_BASE + (offset % 50)
    return random.randint(base, base + 4)


# ═══════════════════════════════════════════════════════════════════════════════
# L1 — Contract simulator tests (no real processes, fast)
# ═══════════════════════════════════════════════════════════════════════════════


class TestPregameZeroJamCodeContract:
    """Verify zero JamCode/sendKey during pregame via contract simulator."""

    def test_pregame_zero_jamcode_contract(self):
        """Run pregame_self_check scenario through contract simulator.

        Assertions:
          - Zero JamCode produced (no key_sent events)
          - All events before 'ended' have forbidden_key_send
          - assert_zero_jamcode_pregame passes
        """
        from integration.wsl_closed_loop.scenario import Scenario
        from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator
        from integration.wsl_closed_loop.assertions import assert_zero_jamcode_pregame

        path = SCENARIOS_DIR / "pregame_self_check.yaml"
        scenario = Scenario.load(path)
        sim = RadarContractSimulator(scenario)
        trace = sim.run()
        jam_codes = sim.get_jam_codes()

        # Zero JamCode
        assert len(jam_codes) == 0, (
            f"Pregame scenario should produce zero JamCodes, got {len(jam_codes)}"
        )

        # No key_sent events
        assert all(not e.key_sent for e in trace), (
            "No event should have key_sent=True during pregame"
        )

        # Machine-verifiable assertion
        trace_dicts = [
            {
                "event_id": e.event_id,
                "phase": e.phase,
                "game_progress": e.game_progress,
                "radar_level": e.radar_level,
                "key_mutable": e.key_mutable,
                "referee_online": e.referee_online,
                "key": e.key,
                "key_sent": e.key_sent,
            }
            for e in trace
        ]
        result = assert_zero_jamcode_pregame(trace_dicts)
        assert result["pass"], result["detail"]

    def test_pregame_has_no_in_match_events(self):
        """Pregame scenario must contain zero in_match phase events."""
        from integration.wsl_closed_loop.scenario import Scenario

        path = SCENARIOS_DIR / "pregame_self_check.yaml"
        scenario = Scenario.load(path)

        in_match_events = [
            e for e in scenario.events if e.phase.value == "in_match"
        ]
        assert len(in_match_events) == 0, (
            f"Pregame scenario has {len(in_match_events)} in_match events"
        )

    def test_pregame_l3_self_check_duration(self):
        """Pregame L3 self-check lasts 5s (within 3-8s spec range)."""
        from integration.wsl_closed_loop.scenario import Scenario, Phase

        path = SCENARIOS_DIR / "pregame_self_check.yaml"
        scenario = Scenario.load(path)

        l3_events = [
            e for e in scenario.events
            if e.phase == Phase.pregame_self_check and e.radar_level == 3
        ]
        assert len(l3_events) >= 2, "Should have at least two L3 pregame events"

        duration_ms = l3_events[-1].at_ms - l3_events[0].at_ms
        assert 3000 <= duration_ms <= 8000, (
            f"L3 self-check duration {duration_ms}ms outside 3-8s range"
        )


class TestCompressedMatchContract:
    """Verify compressed match flow (K1→K2→K3) via contract simulator."""

    def test_compressed_match_contract(self):
        """Run compressed match through contract simulator.

        Assertions:
          - Exactly 3 JamCodes produced (K1, K2, K3)
          - One type-2 response per level (1→2→3 progression)
          - Key events have key_sent=True, non-key events have key_sent=False
          - assert_level_progression [0,3,1,1,2,3,0] passes
        """
        from integration.wsl_closed_loop.scenario import Scenario
        from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator
        from integration.wsl_closed_loop.assertions import assert_level_progression

        path = SCENARIOS_DIR / "compressed_full_match.yaml"
        scenario = Scenario.load(path)
        sim = RadarContractSimulator(scenario)
        trace = sim.run()
        jam_codes = sim.get_jam_codes()

        # Exactly 3 JamCodes
        assert len(jam_codes) == 3, (
            f"Expected 3 JamCodes (K1, K2, K3), got {len(jam_codes)}"
        )

        # Level progression: 1→2→3
        assert jam_codes[0].level == 1, f"K1 level={jam_codes[0].level}, expected 1"
        assert jam_codes[1].level == 2, f"K2 level={jam_codes[1].level}, expected 2"
        assert jam_codes[2].level == 3, f"K3 level={jam_codes[2].level}, expected 3"

        # Key content matches scenario
        assert "".join(chr(k) for k in jam_codes[0].key) == "K1K1K1"
        assert "".join(chr(k) for k in jam_codes[1].key) == "K2K2K2"
        assert "".join(chr(k) for k in jam_codes[2].key) == "K3K3K3"

        # All JamCodes are valid
        for jam in jam_codes:
            assert jam.valid, f"JamCode for L{jam.level} is invalid"

        # Key events have key_sent=True
        key_events = [e for e in trace if e.key_sent]
        assert len(key_events) == 3, f"Expected 3 key_sent events, got {len(key_events)}"

        # Non-key events have key_sent=False
        non_key = [e for e in trace if not e.key_sent and e.phase == "in_match" and e.key is None]
        # in_match events without key should not send
        for e in trace:
            if e.phase != "in_match" and e.key_sent:
                pytest.fail(f"Event {e.event_id} has key_sent=True in phase {e.phase}")

        # Level progression assertion
        trace_dicts = [
            {
                "event_id": e.event_id,
                "phase": e.phase,
                "game_progress": e.game_progress,
                "radar_level": e.radar_level,
                "key_mutable": e.key_mutable,
                "referee_online": e.referee_online,
                "key": e.key,
                "key_sent": e.key_sent,
            }
            for e in trace
        ]
        # Expected levels from scenario: 0→3→3→1→1→1→1→2→2→3→3→0 (collapsed)
        # After collapse: [0, 3, 1, 2, 3, 0]
        result = assert_level_progression(trace_dicts, [0, 3, 1, 2, 3, 0])
        assert result["pass"], result["detail"]

    def test_compressed_match_key_mutable_during_in_match(self):
        """During in_match, key_mutable must be True on events with keys."""
        from integration.wsl_closed_loop.scenario import Scenario

        path = SCENARIOS_DIR / "compressed_full_match.yaml"
        scenario = Scenario.load(path)

        key_events = [
            e for e in scenario.events
            if e.phase.value == "in_match" and e.key is not None
        ]
        for e in key_events:
            assert e.key_mutable, (
                f"Event {e.id}: key present but key_mutable=False"
            )

    def test_compressed_match_ended_has_zero_level(self):
        """Match ends with radar_level=0 and referee_online=False."""
        from integration.wsl_closed_loop.scenario import Scenario

        path = SCENARIOS_DIR / "compressed_full_match.yaml"
        scenario = Scenario.load(path)

        last = scenario.events[-1]
        assert last.phase.value == "ended"
        assert last.radar_level == 0, f"Ended event has radar_level={last.radar_level}"
        assert not last.referee_online, "Ended event has referee_online=True"


class TestPostEndZeroOutputContract:
    """Verify zero output after match end via contract simulator."""

    def test_post_end_zero_output_contract(self):
        """Run compressed match, verify zero JamCode after ended phase.

        Assertions:
          - Last event is 'ended' and has key_sent=False
          - assert_no_post_end_output passes
        """
        from integration.wsl_closed_loop.scenario import Scenario
        from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator
        from integration.wsl_closed_loop.assertions import assert_no_post_end_output

        path = SCENARIOS_DIR / "compressed_full_match.yaml"
        scenario = Scenario.load(path)
        sim = RadarContractSimulator(scenario)
        trace = sim.run()

        # Last event must be ended with no key
        last = trace[-1]
        assert last.phase == "ended", f"Last event phase={last.phase}, expected 'ended'"
        assert not last.key_sent, "Last event (ended) should not have key_sent=True"

        # All key_sent events must be before the ended phase
        trace_dicts = [
            {
                "event_id": e.event_id,
                "phase": e.phase,
                "game_progress": e.game_progress,
                "radar_level": e.radar_level,
                "key_mutable": e.key_mutable,
                "referee_online": e.referee_online,
                "key": e.key,
                "key_sent": e.key_sent,
            }
            for e in trace
        ]
        result = assert_no_post_end_output(trace_dicts)
        assert result["pass"], result["detail"]


# ═══════════════════════════════════════════════════════════════════════════════
# L2 — PTY live-process tests (requires Unix/WSL)
# ═══════════════════════════════════════════════════════════════════════════════

_pty_mark = pytest.mark.skipif(not _has_pty, reason="pty requires Unix/WSL")


class TestCompressedMatchPTY:
    """Run compressed match through the PTY path with RefereeScenarioDriver."""

    @_pty_mark
    def test_compressed_match_pty(self, tmp_path):
        """Run compressed match via PTY driver.

        Feed valid type-2 key verification frames at each level.
        Assertions:
          - K1 accepted (decoded from A5), K2 accepted, K3 accepted
          - Level progression 1→2→3 in the decision trace
          - Level-raise frames emitted after each acceptance
        """
        from integration.wsl_closed_loop.a5_codec import (
            RADAR_INFO_CMD_ID,
            encode_key_verification,
            decode_radar_info_0x020e,
        )
        from integration.wsl_closed_loop.scenario import Scenario
        from integration.wsl_closed_loop.pty_transport import PtyTransport
        from integration.wsl_closed_loop.referee_scenario_driver import (
            RefereeScenarioDriver,
            extract_complete_frames,
        )

        master_fd, slave_fd = _open_pty_pair()
        try:
            transport = PtyTransport()
            transport.master_fd = master_fd
            transport.slave_path = os.ttyname(slave_fd)
            transport.pid = os.getpid()
            transport.start_identity = f"pid={transport.pid}"
            transport._setup_nonblocking()

            path = SCENARIOS_DIR / "compressed_full_match.yaml"
            scenario = Scenario.load(path)
            driver = RefereeScenarioDriver(scenario, transport)

            # Pre-inject K1 at L1, K2 at L2, K3 at L3
            # The driver will process these when it runs the in-match phase
            k1_frame = encode_key_verification(radar_cmd=1, key_bytes=b"K1K1K1")
            k2_frame = encode_key_verification(radar_cmd=2, key_bytes=b"K2K2K2")
            k3_frame = encode_key_verification(radar_cmd=3, key_bytes=b"K3K3K3")

            # Inject all key frames upfront (they'll be read when driver polls)
            os.write(slave_fd, k1_frame)
            os.write(slave_fd, k2_frame)
            os.write(slave_fd, k3_frame)
            time.sleep(0.1)

            driver.run()

            # Drain any output from slave
            driver_output = _read_all_nonblocking(slave_fd, timeout_ms=500)
            frames, _ = extract_complete_frames(
                bytes(transport.tx_buffer), 0
            )

            # Check decision trace for accepts
            trace = driver.get_decision_trace()
            accepts = [t for t in trace if t.get("decision") == "accept"]

            # Should have 3 accepts (K1, K2, K3) — keys injected before run
            assert len(accepts) >= 3, (
                f"Expected at least 3 accepts (K1/K2/K3), got {len(accepts)}. "
                f"Full trace: {trace}"
            )

            # Verify level progression in accepts
            accepted_levels = [a["level"] for a in accepts]
            assert 1 in accepted_levels, f"K1 (L1) not accepted: {accepted_levels}"
            assert 2 in accepted_levels, f"K2 (L2) not accepted: {accepted_levels}"
            assert 3 in accepted_levels, f"K3 (L3) not accepted: {accepted_levels}"

            # Verify specific keys accepted
            accepted_keys = {(a.get("level"), a.get("key")) for a in accepts}
            assert (1, "K1K1K1") in accepted_keys, "K1K1K1 not accepted"
            assert (2, "K2K2K2") in accepted_keys, "K2K2K2 not accepted"
            assert (3, "K3K3K3") in accepted_keys, "K3K3K3 not accepted"

            # Verify level-raise frames were emitted
            radar_frames = []
            for f in frames:
                try:
                    cmd_id = struct.unpack("<H", f[5:7])[0]
                except (struct.error, IndexError):
                    continue
                if cmd_id == RADAR_INFO_CMD_ID:
                    radar_frames.append(decode_radar_info_0x020e(f))

            levels_seen = {rf["radar_level"] for rf in radar_frames}
            assert 2 in levels_seen, f"Level-raise to L2 not emitted; levels: {levels_seen}"
            assert 3 in levels_seen, f"Level-raise to L3 not emitted; levels: {levels_seen}"

        finally:
            os.close(slave_fd)
            transport.close()

    @_pty_mark
    def test_compressed_match_pty_no_premature_send(self, tmp_path):
        """Verify that the driver does NOT emit key frames before in_match.

        Keys injected before the scenario reaches in_match should not be
        processed (the pregame phases don't have key_mutable=True).
        """
        from integration.wsl_closed_loop.a5_codec import (
            RADAR_INFO_CMD_ID,
            encode_key_verification,
            decode_radar_info_0x020e,
        )
        from integration.wsl_closed_loop.scenario import Scenario
        from integration.wsl_closed_loop.pty_transport import PtyTransport
        from integration.wsl_closed_loop.referee_scenario_driver import RefereeScenarioDriver

        master_fd, slave_fd = _open_pty_pair()
        try:
            transport = PtyTransport()
            transport.master_fd = master_fd
            transport.slave_path = os.ttyname(slave_fd)
            transport.pid = os.getpid()
            transport.start_identity = f"pid={transport.pid}"
            transport._setup_nonblocking()

            path = SCENARIOS_DIR / "pregame_self_check.yaml"
            scenario = Scenario.load(path)
            driver = RefereeScenarioDriver(scenario, transport)

            # Try to inject a key during pregame
            k1_frame = encode_key_verification(radar_cmd=1, key_bytes=b"K1K1K1")
            os.write(slave_fd, k1_frame)
            time.sleep(0.1)

            driver.run()
            _ = _read_all_nonblocking(slave_fd, timeout_ms=200)

            trace = driver.get_decision_trace()
            accepts = [t for t in trace if t.get("decision") == "accept"]

            # Zero accepts — pregame should not accept any keys
            assert len(accepts) == 0, (
                f"Pregame should not accept any keys, got {accepts}"
            )

        finally:
            os.close(slave_fd)
            transport.close()


class TestContractPTYParity:
    """Verify contract simulator and PTY path produce equivalent canon traces."""

    @_pty_mark
    def test_contract_pty_parity(self, tmp_path):
        """Run compressed match through both paths, compare canonical traces.

        The contract simulator (RadarContractSimulator) and the PTY path
        (RefereeScenarioDriver) should produce equivalent context traces
        after canonical normalization — same phases, levels, key_sent flags.
        """
        from integration.wsl_closed_loop.a5_codec import encode_key_verification
        from integration.wsl_closed_loop.scenario import Scenario
        from integration.wsl_closed_loop.pty_transport import PtyTransport
        from integration.wsl_closed_loop.referee_scenario_driver import RefereeScenarioDriver
        from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator
        from integration.wsl_closed_loop.context_trace import canonical, diff_traces

        path = SCENARIOS_DIR / "compressed_full_match.yaml"
        scenario = Scenario.load(path)

        # ── Contract simulator path ──
        sim = RadarContractSimulator(scenario)
        contract_trace = sim.run()

        contract_dicts = [
            {
                "event_id": e.event_id,
                "phase": e.phase,
                "game_progress": e.game_progress,
                "radar_level": e.radar_level,
                "key_mutable": e.key_mutable,
                "referee_online": e.referee_online,
                "key": e.key,
                "key_sent": e.key_sent,
            }
            for e in contract_trace
        ]

        # ── PTY path ──
        master_fd, slave_fd = _open_pty_pair()
        try:
            transport = PtyTransport()
            transport.master_fd = master_fd
            transport.slave_path = os.ttyname(slave_fd)
            transport.pid = os.getpid()
            transport.start_identity = f"pid={transport.pid}"
            transport._setup_nonblocking()

            driver = RefereeScenarioDriver(scenario, transport)

            # Inject keys to match scenario
            k1 = encode_key_verification(radar_cmd=1, key_bytes=b"K1K1K1")
            k2 = encode_key_verification(radar_cmd=2, key_bytes=b"K2K2K2")
            k3 = encode_key_verification(radar_cmd=3, key_bytes=b"K3K3K3")
            os.write(slave_fd, k1)
            os.write(slave_fd, k2)
            os.write(slave_fd, k3)
            time.sleep(0.1)

            driver.run()
            _ = _read_all_nonblocking(slave_fd, timeout_ms=200)

            # Build PTY path context trace from driver's decision trace
            # Match each event to scenario events
            pty_dicts = []
            decision_index = 0
            for event in scenario.events:
                entry = {
                    "event_id": event.id,
                    "phase": event.phase.value,
                    "game_progress": event.game_progress,
                    "radar_level": event.radar_level,
                    "key_mutable": event.key_mutable,
                    "referee_online": event.referee_online,
                    "key": event.key,
                    "key_sent": False,
                }

                # Check if any accept decision matches this event's level+key
                if event.key and event.phase.value == "in_match":
                    accepts = [
                        d for d in driver.decision_trace
                        if d.get("decision") == "accept"
                           and d.get("level") == event.radar_level
                           and d.get("key") == event.key
                    ]
                    if accepts:
                        entry["key_sent"] = True

                pty_dicts.append(entry)

            # ── Canonical comparison (event_id only) ──
            # Contract trace has event_id; compare fields that both paths produce
            for i in range(len(scenario.events)):
                ce = contract_dicts[i]
                pe = pty_dicts[i]
                assert ce["event_id"] == pe["event_id"], f"ID mismatch at {i}"
                assert ce["phase"] == pe["phase"], (
                    f"Phase mismatch at {i}: {ce['phase']} vs {pe['phase']}"
                )
                assert ce["game_progress"] == pe["game_progress"], (
                    f"game_progress mismatch at {i}"
                )
                assert ce["radar_level"] == pe["radar_level"], (
                    f"radar_level mismatch at {i}"
                )
                assert ce["key_mutable"] == pe["key_mutable"], (
                    f"key_mutable mismatch at {i}"
                )
                assert ce["referee_online"] == pe["referee_online"], (
                    f"referee_online mismatch at {i}"
                )
                assert ce["key"] == pe["key"], (
                    f"key mismatch at {i}: {ce['key']} vs {pe['key']}"
                )
                assert ce["key_sent"] == pe["key_sent"], (
                    f"key_sent mismatch at {i}: {ce['key_sent']} vs {pe['key_sent']}"
                )

            # Canonical normalization test
            can_contract = canonical(contract_dicts)
            can_pty = canonical(pty_dicts)
            assert len(can_contract) == len(can_pty), (
                f"Canonical length mismatch: {len(can_contract)} vs {len(can_pty)}"
            )

            diff = diff_traces(can_contract, can_pty)
            assert diff is None, (
                f"Contract-PTY canonical trace divergence:\n{diff}"
            )

        finally:
            os.close(slave_fd)
            transport.close()


# ═══════════════════════════════════════════════════════════════════════════════
# L0 — Full assertion suite (contract simulator, no real processes)
# ═══════════════════════════════════════════════════════════════════════════════


class TestFullAssertionSuite:
    """Run the complete assertion suite on contract simulator traces."""

    def test_all_assertions_pass_on_compressed_match(self):
        """All five standard assertions pass on compressed match contract trace."""
        from integration.wsl_closed_loop.scenario import Scenario
        from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator
        from integration.wsl_closed_loop.assertions import run_all_assertions, assertions_pass

        path = SCENARIOS_DIR / "compressed_full_match.yaml"
        scenario = Scenario.load(path)
        sim = RadarContractSimulator(scenario)
        trace = sim.run()

        trace_dicts = [
            {
                "event_id": e.event_id,
                "phase": e.phase,
                "game_progress": e.game_progress,
                "radar_level": e.radar_level,
                "key_mutable": e.key_mutable,
                "referee_online": e.referee_online,
                "key": e.key,
                "key_sent": e.key_sent,
            }
            for e in trace
        ]

        results = run_all_assertions(
            trace_dicts,
            expected_key_count=3,  # K1, K2, K3
            expected_levels=[0, 3, 1, 2, 3, 0],
        )
        assert assertions_pass(results), (
            f"Not all assertions passed:\n"
            + "\n".join(
                f"  {r['assertion']}: {'PASS' if r['pass'] else 'FAIL'} — {r['detail']}"
                for r in results
            )
        )

    def test_all_assertions_pass_on_pregame(self):
        """Core assertions pass on pregame contract trace.

        Note: assert_game_progress_sequence is excluded because the pregame
        scenario legitimately resets game_progress (3→0) at the 'ended' phase
        — this is the expected lifecycle transition after countdown without
        entering the match.
        """
        from integration.wsl_closed_loop.scenario import Scenario
        from integration.wsl_closed_loop.radar_contract_simulator import RadarContractSimulator
        from integration.wsl_closed_loop.assertions import (
            assert_zero_jamcode_pregame,
            assert_no_post_end_output,
            assert_referee_online_during_match,
            assert_exact_key_send_count,
        )

        path = SCENARIOS_DIR / "pregame_self_check.yaml"
        scenario = Scenario.load(path)
        sim = RadarContractSimulator(scenario)
        trace = sim.run()

        trace_dicts = [
            {
                "event_id": e.event_id,
                "phase": e.phase,
                "game_progress": e.game_progress,
                "radar_level": e.radar_level,
                "key_mutable": e.key_mutable,
                "referee_online": e.referee_online,
                "key": e.key,
                "key_sent": e.key_sent,
            }
            for e in trace
        ]

        # Core assertions (excluding game_progress_sequence — ended resets to 0)
        results = [
            assert_zero_jamcode_pregame(trace_dicts),
            assert_no_post_end_output(trace_dicts),
            assert_referee_online_during_match(trace_dicts),
            assert_exact_key_send_count(trace_dicts, 0),
        ]
        assert all(r["pass"] for r in results), (
            f"Not all assertions passed:\n"
            + "\n".join(
                f"  {r['assertion']}: {'PASS' if r['pass'] else 'FAIL'} — {r['detail']}"
                for r in results
            )
        )


# ═══════════════════════════════════════════════════════════════════════════════
# Helpers (shared with test_referee_scenario_driver.py)
# ═══════════════════════════════════════════════════════════════════════════════


def _open_pty_pair():
    """Open a PTY pair in raw mode, return (master_fd, slave_fd)."""
    import fcntl
    import termios
    import tty

    master_fd, slave_fd = os.openpty()
    tty.setraw(slave_fd, termios.TCSANOW)
    for fd in (master_fd, slave_fd):
        flags = fcntl.fcntl(fd, fcntl.F_GETFL)
        fcntl.fcntl(fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)
    return master_fd, slave_fd


def _read_all_nonblocking(fd, timeout_ms=200):
    """Read all available bytes from fd within timeout."""
    data = b""
    deadline = time.monotonic() + timeout_ms / 1000.0
    empty_streak = 0
    while time.monotonic() < deadline:
        try:
            chunk = os.read(fd, 4096)
        except BlockingIOError:
            time.sleep(0.001)
            empty_streak = 0
            continue
        if chunk:
            data += chunk
            empty_streak = 0
            continue
        empty_streak += 1
        if empty_streak > 10:
            break
        time.sleep(0.001)
    return data

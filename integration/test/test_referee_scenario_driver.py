"""Tests for PTY referee scenario driver (Task 7).

RED phase: these tests will fail until pty_transport.py and
referee_scenario_driver.py are created.
"""

import os
import struct
import time
from pathlib import Path

import pytest

# ── Platform guard: pty is Unix-only ──
_has_pty = hasattr(os, "openpty")

pytestmark = pytest.mark.skipif(not _has_pty, reason="pty requires Unix/WSL")

# Will fail with ImportError until modules exist (RED phase)
from integration.wsl_closed_loop.a5_codec import (
    SOF,
    RADAR_INFO_CMD_ID,
    ROBOT_INTERACTION_CMD_ID,
    DATA_CMD_ID_RADAR,
    RECEIVER_ID_REFEREE,
    KEY_VERIFICATION_TYPE,
    GAME_STATE_CMD_ID,
    encode_key_verification,
    encode_radar_info_0x020e,
    decode_0x0301,
    decode_radar_info_0x020e,
    decode_game_state,
)
from integration.wsl_closed_loop.scenario import Scenario, Phase


# ── Helpers ────────────────────────────────────────────────────────────────


def _make_minimal_scenario():
    """A minimal in_match→ended scenario for response-processing tests."""
    return Scenario.from_dict(
        {
            "events": [
                {
                    "id": "match_start",
                    "at_ms": 0,
                    "phase": "in_match",
                    "game_progress": 4,
                    "radar_level": 1,
                    "key_mutable": True,
                    "referee_online": True,
                },
                {
                    "id": "match_ended",
                    "at_ms": 100,
                    "phase": "ended",
                    "game_progress": 5,
                    "radar_level": 0,
                    "key_mutable": False,
                    "referee_online": False,
                },
            ]
        }
    )


def _make_compressed_scenario():
    """Load the compressed full match scenario YAML."""
    from pathlib import Path as P

    repo_root = P(__file__).resolve().parents[2]
    path = repo_root / "integration" / "scenarios" / "compressed_full_match.yaml"
    return Scenario.load(path)


def _open_pty_pair():
    """Open a PTY pair, return (master_fd, slave_fd)."""
    import fcntl
    import termios
    import tty

    master_fd, slave_fd = os.openpty()
    # CRITICAL: Set raw mode on slave so binary A5 frames pass through
    # without line-discipline mangling (0x0A, 0x0D, 0x13 etc.)
    tty.setraw(slave_fd, termios.TCSANOW)
    # Set non-blocking on both
    for fd in (master_fd, slave_fd):
        flags = fcntl.fcntl(fd, fcntl.F_GETFL)
        fcntl.fcntl(fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)
    return master_fd, slave_fd


def _read_all_nonblocking(fd, timeout_ms=200):
    """Read all available bytes from fd within timeout.

    Uses non-blocking os.read() with short poll — NOT select(), which
    can silently fail to wake up on PTY file descriptors.

    Treats an empty read (b'') as a transient PTY quirk — the line
    discipline may return empty bytes instead of EAGAIN — and keeps
    polling until the timeout expires.  Only a run of 10 consecutive
    empty reads is treated as genuine EOF.
    """
    data = b""
    deadline = time.monotonic() + timeout_ms / 1000.0
    empty_streak = 0
    while time.monotonic() < deadline:
        try:
            chunk = os.read(fd, 4096)
        except BlockingIOError:
            time.sleep(0.001)  # 1 ms poll
            empty_streak = 0
            continue
        if chunk:
            data += chunk
            empty_streak = 0
            # Keep reading while data is flowing — don't sleep between chunks
            continue
        # Empty read — spurious on PTY; poll a few more times
        empty_streak += 1
        if empty_streak > 10:  # 10 consecutive empty reads ≈ real EOF
            break
        time.sleep(0.001)
    return data


def _extract_frames(buffer: bytes):
    """Extract complete A5 frames from a byte buffer using SOF markers."""
    frames = []
    i = 0
    while i < len(buffer):
        sof_idx = buffer.find(bytes([SOF]), i)
        if sof_idx == -1:
            break
        if sof_idx + 5 > len(buffer):
            break
        data_length = struct.unpack("<H", buffer[sof_idx + 1 : sof_idx + 3])[0]
        frame_size = data_length + 9
        if sof_idx + frame_size > len(buffer):
            break
        frame = buffer[sof_idx : sof_idx + frame_size]
        frames.append(frame)
        i = sof_idx + frame_size
    return frames


# ── Tests ──────────────────────────────────────────────────────────────────


class TestDriverWritesScheduledA5Frames:
    """Verify the driver writes game-state and radar-info frames at scheduled times."""

    def test_driver_writes_scheduled_a5_frames(self, tmp_path):
        """Using pty.openpty(), create driver for compressed match scenario.
        Verify it writes game-state frames at the scheduled times."""
        from integration.wsl_closed_loop.pty_transport import PtyTransport
        from integration.wsl_closed_loop.referee_scenario_driver import (
            RefereeScenarioDriver,
        )

        master_fd, slave_fd = _open_pty_pair()
        try:
            transport = PtyTransport()
            transport.master_fd = master_fd
            transport.slave_path = os.ttyname(slave_fd)
            transport.pid = os.getpid()
            transport.start_identity = f"pid={transport.pid}"
            transport._setup_nonblocking()

            scenario = _make_compressed_scenario()
            driver = RefereeScenarioDriver(scenario, transport)

            # Record start time, then run scenario in a tight loop
            # (timing will be compressed since at_ms values are small)
            start = time.monotonic()
            driver.run()
            elapsed = time.monotonic() - start

            # Read everything the driver wrote to the PTY
            driver_output = _read_all_nonblocking(slave_fd)
            frames = _extract_frames(driver_output)

            # We should have at least N events worth of game-state frames
            # and N events worth of radar-info frames
            game_state_frames = []
            radar_info_frames = []
            for f in frames:
                try:
                    cmd_id = struct.unpack("<H", f[5:7])[0]
                except (struct.error, IndexError):
                    continue
                if cmd_id == GAME_STATE_CMD_ID:
                    game_state_frames.append(f)
                elif cmd_id == RADAR_INFO_CMD_ID:
                    radar_info_frames.append(f)

            n_events = len(scenario.events)
            # Some events might emit frames, plus potential level-raise frames
            assert len(game_state_frames) >= n_events, (
                f"Expected at least {n_events} game-state frames, "
                f"got {len(game_state_frames)}"
            )
            assert len(radar_info_frames) >= n_events, (
                f"Expected at least {n_events} radar-info frames, "
                f"got {len(radar_info_frames)}"
            )

            # Verify first game-state frame matches first event
            first_gs = decode_game_state(game_state_frames[0])
            assert first_gs["game_progress"] == scenario.events[0].game_progress

        finally:
            os.close(slave_fd)
            transport.close()


class TestDriverRecordsRawBytes:
    """Verify serial_rx.bin and serial_tx.bin are created with correct byte content."""

    def test_driver_records_raw_bytes(self, tmp_path):
        from integration.wsl_closed_loop.pty_transport import PtyTransport
        from integration.wsl_closed_loop.referee_scenario_driver import (
            RefereeScenarioDriver,
        )

        master_fd, slave_fd = _open_pty_pair()
        try:
            transport = PtyTransport()
            transport.master_fd = master_fd
            transport.slave_path = os.ttyname(slave_fd)
            transport.pid = os.getpid()
            transport.start_identity = f"pid={transport.pid}"
            transport._setup_nonblocking()

            scenario = _make_compressed_scenario()
            driver = RefereeScenarioDriver(scenario, transport)

            # Write a key-verification frame to the slave before running
            key_frame = encode_key_verification(
                radar_cmd=1,
                key_bytes=b"K1K1K1",
                sender_id=0x0009,
            )
            os.write(slave_fd, key_frame)
            # Give it a moment to be readable
            time.sleep(0.05)

            driver.run()

            # Drain and save evidence
            driver_output = _read_all_nonblocking(slave_fd)
            transport.rx_buffer.extend(driver_output)

            evidence_dir = tmp_path / "evidence"
            transport.save_evidence(evidence_dir)

            rx_path = evidence_dir / "serial_rx.bin"
            tx_path = evidence_dir / "serial_tx.bin"

            assert rx_path.is_file(), "serial_rx.bin was not created"
            assert tx_path.is_file(), "serial_tx.bin was not created"

            # TX should contain the game-state and radar-info frames the driver wrote
            tx_bytes = tx_path.read_bytes()
            assert len(tx_bytes) > 0, "serial_tx.bin is empty"
            assert bytes([SOF]) in tx_bytes, "serial_tx.bin missing SOF marker"

            # RX should contain the key verification frame we injected
            rx_bytes = rx_path.read_bytes()
            assert len(rx_bytes) > 0, "serial_rx.bin is empty"
            assert bytes([SOF]) in rx_bytes, "serial_rx.bin missing SOF marker"

        finally:
            os.close(slave_fd)
            transport.close()


class TestDriverParsesRadarResponse:
    """Feed a valid type-2 0x0301 frame; driver must decode it correctly."""

    def test_driver_parses_radar_response(self, tmp_path):
        from integration.wsl_closed_loop.pty_transport import PtyTransport
        from integration.wsl_closed_loop.referee_scenario_driver import (
            RefereeScenarioDriver,
        )

        master_fd, slave_fd = _open_pty_pair()
        try:
            transport = PtyTransport()
            transport.master_fd = master_fd
            transport.slave_path = os.ttyname(slave_fd)
            transport.pid = os.getpid()
            transport.start_identity = f"pid={transport.pid}"
            transport._setup_nonblocking()

            scenario = _make_minimal_scenario()
            driver = RefereeScenarioDriver(scenario, transport)

            # Build a valid type-2 key verification frame
            key_frame = encode_key_verification(
                radar_cmd=1,
                key_bytes=b"AbCdEf",
                sender_id=0x0009,
            )

            # Verify our frame is well-formed
            decoded = decode_0x0301(key_frame)
            assert decoded["password_type"] == KEY_VERIFICATION_TYPE
            assert decoded["receiver_id"] == RECEIVER_ID_REFEREE
            assert decoded["key"] == b"AbCdEf"

            # Feed the frame through the PTY slave
            os.write(slave_fd, key_frame)
            time.sleep(0.05)

            driver.run()

            # Drain any output from slave side
            _ = _read_all_nonblocking(slave_fd)

            # Check decision trace for an accept entry
            trace = driver.get_decision_trace()
            accepts = [t for t in trace if t.get("decision") == "accept"]
            rejects = [t for t in trace if t.get("decision") == "reject"]

            # Should have accepted the valid type-2 frame
            assert len(accepts) >= 1, (
                f"Expected at least 1 accept, got {accepts}. "
                f"Rejects: {rejects}"
            )

            # The accepted key should match
            accepted = accepts[0]
            assert accepted["key"] == "AbCdEf"

        finally:
            os.close(slave_fd)
            transport.close()


class TestDriverRejectsType3:
    """Feed a frame with user_data[1]=3 → driver rejects it."""

    def test_driver_rejects_type3(self, tmp_path):
        from integration.wsl_closed_loop.pty_transport import PtyTransport
        from integration.wsl_closed_loop.referee_scenario_driver import (
            RefereeScenarioDriver,
        )

        master_fd, slave_fd = _open_pty_pair()
        try:
            transport = PtyTransport()
            transport.master_fd = master_fd
            transport.slave_path = os.ttyname(slave_fd)
            transport.pid = os.getpid()
            transport.start_identity = f"pid={transport.pid}"
            transport._setup_nonblocking()

            scenario = _make_minimal_scenario()
            driver = RefereeScenarioDriver(scenario, transport)

            # Build type-3 key verification frame (password_type=3)
            from integration.wsl_closed_loop.a5_codec import (
                _build_full_frame,
            )
            import struct as _struct

            # Manually build a 0x0301 frame with type-3
            payload = _struct.pack("<H", DATA_CMD_ID_RADAR)  # 0x0121
            payload += _struct.pack("<H", 0x0009)  # sender_id
            payload += _struct.pack("<H", RECEIVER_ID_REFEREE)  # receiver
            payload += _struct.pack("B", 1)  # radar_cmd
            payload += _struct.pack("B", 3)  # password_type=3 (rejected!)
            payload += b"DECODE"  # 6-byte key

            type3_frame = _build_full_frame(ROBOT_INTERACTION_CMD_ID, payload, seq=0)

            os.write(slave_fd, type3_frame)
            time.sleep(0.05)

            driver.run()
            _ = _read_all_nonblocking(slave_fd)

            trace = driver.get_decision_trace()
            rejects = [t for t in trace if t.get("decision") == "reject"]

            # Must have at least one reject for not_type2
            type3_rejects = [r for r in rejects if r.get("reason") == "not_type2"]
            assert len(type3_rejects) >= 1, (
                f"Expected reject for type-3, got trace: {trace}"
            )

        finally:
            os.close(slave_fd)
            transport.close()


class TestDriverRejectsEmptyKey:
    """Feed a frame with empty key → driver rejects."""

    def test_driver_rejects_empty_key(self, tmp_path):
        from integration.wsl_closed_loop.pty_transport import PtyTransport
        from integration.wsl_closed_loop.referee_scenario_driver import (
            RefereeScenarioDriver,
        )

        master_fd, slave_fd = _open_pty_pair()
        try:
            transport = PtyTransport()
            transport.master_fd = master_fd
            transport.slave_path = os.ttyname(slave_fd)
            transport.pid = os.getpid()
            transport.start_identity = f"pid={transport.pid}"
            transport._setup_nonblocking()

            scenario = _make_minimal_scenario()
            driver = RefereeScenarioDriver(scenario, transport)

            # Build frame with empty 6-byte key (all zeros)
            from integration.wsl_closed_loop.a5_codec import (
                _build_full_frame,
            )

            payload = struct.pack("<H", DATA_CMD_ID_RADAR)
            payload += struct.pack("<H", 0x0009)  # sender_id
            payload += struct.pack("<H", RECEIVER_ID_REFEREE)
            payload += struct.pack("B", 1)  # radar_cmd
            payload += struct.pack("B", 2)  # type-2
            payload += b"\x00\x00\x00\x00\x00\x00"  # empty key (6 null bytes)

            empty_key_frame = _build_full_frame(ROBOT_INTERACTION_CMD_ID, payload, seq=0)

            os.write(slave_fd, empty_key_frame)
            time.sleep(0.05)

            driver.run()
            _ = _read_all_nonblocking(slave_fd)

            trace = driver.get_decision_trace()
            rejects = [t for t in trace if t.get("decision") == "reject"]
            key_rejects = [
                r
                for r in rejects
                if "invalid_key" in str(r.get("reason", ""))
            ]
            assert len(key_rejects) >= 1, (
                f"Expected reject for empty key, got trace: {trace}"
            )

        finally:
            os.close(slave_fd)
            transport.close()


class TestDriverRejectsWrongReceiver:
    """Feed a frame with wrong receiver_id → driver rejects."""

    def test_driver_rejects_wrong_receiver(self, tmp_path):
        from integration.wsl_closed_loop.pty_transport import PtyTransport
        from integration.wsl_closed_loop.referee_scenario_driver import (
            RefereeScenarioDriver,
        )

        master_fd, slave_fd = _open_pty_pair()
        try:
            transport = PtyTransport()
            transport.master_fd = master_fd
            transport.slave_path = os.ttyname(slave_fd)
            transport.pid = os.getpid()
            transport.start_identity = f"pid={transport.pid}"
            transport._setup_nonblocking()

            scenario = _make_minimal_scenario()
            driver = RefereeScenarioDriver(scenario, transport)

            # Build frame with wrong receiver (0x9999 instead of 0x8080)
            key_frame = encode_key_verification(
                radar_cmd=1,
                key_bytes=b"K1K1K1",
                sender_id=0x0009,
            )

            # Manually patch the receiver_id in the encoded frame
            # receiver_id is at offset: header(5) + cmd_id(2) + data_cmd_id(2) + sender_id(2) = 11
            # bytes 11-12 are receiver_id
            corrupted = bytearray(key_frame)
            corrupted[11] = 0x99
            corrupted[12] = 0x99
            # Need to recompute CRCs... or just build a custom frame
            from integration.wsl_closed_loop.a5_codec import _build_full_frame

            payload = struct.pack("<H", DATA_CMD_ID_RADAR)
            payload += struct.pack("<H", 0x0009)  # sender_id
            payload += struct.pack("<H", 0x9999)  # WRONG receiver_id
            payload += struct.pack("B", 1)  # radar_cmd
            payload += struct.pack("B", 2)  # type-2
            payload += b"K1K1K1"  # valid key

            wrong_receiver_frame = _build_full_frame(
                ROBOT_INTERACTION_CMD_ID, payload, seq=0
            )

            os.write(slave_fd, wrong_receiver_frame)
            time.sleep(0.05)

            driver.run()
            _ = _read_all_nonblocking(slave_fd)

            trace = driver.get_decision_trace()
            rejects = [t for t in trace if t.get("decision") == "reject"]
            receiver_rejects = [
                r
                for r in rejects
                if "wrong_receiver" in str(r.get("reason", ""))
            ]
            assert len(receiver_rejects) >= 1, (
                f"Expected reject for wrong receiver, got trace: {trace}"
            )

        finally:
            os.close(slave_fd)
            transport.close()


class TestDriverEnforcesTenSecondDuplicate:
    """Same level+key within 10s → second one rejected."""

    def test_driver_enforces_ten_second_duplicate(self, tmp_path):
        import threading

        from integration.wsl_closed_loop.pty_transport import PtyTransport
        from integration.wsl_closed_loop.referee_scenario_driver import (
            RefereeScenarioDriver,
        )

        master_fd, slave_fd = _open_pty_pair()
        try:
            transport = PtyTransport()
            transport.master_fd = master_fd
            transport.slave_path = os.ttyname(slave_fd)
            transport.pid = os.getpid()
            transport.start_identity = f"pid={transport.pid}"
            transport._setup_nonblocking()

            # Two distinct in_match events at the same level so the second
            # identical key is checked against the same (level, key) pair.
            scenario = Scenario.from_dict(
                {
                    "events": [
                        {
                            "id": "match_start",
                            "at_ms": 0,
                            "phase": "in_match",
                            "game_progress": 4,
                            "radar_level": 1,
                            "key_mutable": True,
                            "referee_online": True,
                        },
                        {
                            "id": "still_l1",
                            "at_ms": 50,
                            "phase": "in_match",
                            "game_progress": 4,
                            "radar_level": 1,
                            "key_mutable": True,
                            "referee_online": True,
                        },
                        {
                            "id": "ended",
                            "at_ms": 100,
                            "phase": "ended",
                            "game_progress": 5,
                            "radar_level": 0,
                            "key_mutable": False,
                            "referee_online": False,
                        },
                    ]
                }
            )
            driver = RefereeScenarioDriver(scenario, transport)

            # Build two identical key verification frames
            key_frame_1 = encode_key_verification(
                radar_cmd=1,
                key_bytes=b"K1K1K1",
                sender_id=0x0009,
            )
            key_frame_2 = encode_key_verification(
                radar_cmd=2,
                key_bytes=b"K1K1K1",
                sender_id=0x0009,
            )

            # Feed the first frame before the driver starts
            os.write(slave_fd, key_frame_1)

            # Run driver in background so we can inject the second frame
            # between the two L1 events.
            driver_thread = threading.Thread(target=driver.run)
            driver_thread.start()

            # Inject the duplicate after the first event has processed
            time.sleep(0.02)
            os.write(slave_fd, key_frame_2)

            driver_thread.join()
            _ = _read_all_nonblocking(slave_fd)

            trace = driver.get_decision_trace()
            accepts = [t for t in trace if t.get("decision") == "accept"]
            rejects = [t for t in trace if t.get("decision") == "reject"]

            # First should be accepted
            assert len(accepts) >= 1, f"Expected at least 1 accept, got {accepts}"

            # Second should be rejected (duplicate within 10s)
            dup_rejects = [
                r
                for r in rejects
                if "duplicate" in str(r.get("reason", ""))
            ]
            assert len(dup_rejects) >= 1, (
                f"Expected duplicate reject, got trace: {trace}"
            )

        finally:
            os.close(slave_fd)
            transport.close()


class TestDriverEmitsLevelRaiseAfterValidResponse:
    """After receiving valid type-2 response, driver emits 0x020E with increased level."""

    def test_driver_emits_level_raise_only_after_valid_response(self, tmp_path):
        from integration.wsl_closed_loop.pty_transport import PtyTransport
        from integration.wsl_closed_loop.referee_scenario_driver import (
            RefereeScenarioDriver,
        )

        master_fd, slave_fd = _open_pty_pair()
        try:
            transport = PtyTransport()
            transport.master_fd = master_fd
            transport.slave_path = os.ttyname(slave_fd)
            transport.pid = os.getpid()
            transport.start_identity = f"pid={transport.pid}"
            transport._setup_nonblocking()

            scenario = _make_minimal_scenario()
            driver = RefereeScenarioDriver(scenario, transport)

            # Build a valid type-2 frame
            key_frame = encode_key_verification(
                radar_cmd=1,
                key_bytes=b"AbCdEf",
                sender_id=0x0009,
            )

            os.write(slave_fd, key_frame)
            time.sleep(0.05)

            driver.run()

            # Read what the driver wrote (including level-raise frames)
            driver_output = _read_all_nonblocking(slave_fd)
            frames = _extract_frames(driver_output)

            # Find 0x020E frames
            radar_frames = []
            for f in frames:
                try:
                    cmd_id = struct.unpack("<H", f[5:7])[0]
                except (struct.error, IndexError):
                    continue
                if cmd_id == RADAR_INFO_CMD_ID:
                    radar_frames.append(f)

            # The driver emits radar-info at each event (L1), plus a level-raise (L2)
            # So we should see at least one frame with level=2
            levels_seen = set()
            for f in radar_frames:
                decoded = decode_radar_info_0x020e(f)
                levels_seen.add(decoded["radar_level"])

            # Level 2 must appear (the raise after accepting K1 at L1)
            assert 2 in levels_seen, (
                f"Expected level 2 in radar-info frames after accepting valid "
                f"response. Levels seen: {levels_seen}"
            )

            # The original event specified L1; check that L1 was also emitted
            assert 1 in levels_seen, (
                f"Expected L1 from the original event, levels seen: {levels_seen}"
            )

        finally:
            os.close(slave_fd)
            transport.close()


class TestDriverRejectsKeyWhenNotMutable:
    """A key injected when key_mutable=False must be rejected."""

    def test_rejects_key_when_not_mutable(self, tmp_path):
        from integration.wsl_closed_loop.pty_transport import PtyTransport
        from integration.wsl_closed_loop.referee_scenario_driver import (
            RefereeScenarioDriver,
        )

        master_fd, slave_fd = _open_pty_pair()
        try:
            transport = PtyTransport()
            transport.master_fd = master_fd
            transport.slave_path = os.ttyname(slave_fd)
            transport.pid = os.getpid()
            transport.start_identity = f"pid={transport.pid}"
            transport._setup_nonblocking()

            scenario = Scenario.from_dict(
                {
                    "events": [
                        {
                            "id": "not_mutable",
                            "at_ms": 0,
                            "phase": "pregame_ready",
                            "game_progress": 2,
                            "radar_level": 1,
                            "key_mutable": False,
                            "referee_online": True,
                        },
                        {
                            "id": "ended",
                            "at_ms": 100,
                            "phase": "ended",
                            "game_progress": 5,
                            "radar_level": 0,
                            "key_mutable": False,
                            "referee_online": False,
                        },
                    ]
                }
            )
            driver = RefereeScenarioDriver(scenario, transport)

            key_frame = encode_key_verification(
                radar_cmd=1,
                key_bytes=b"K1K1K1",
            )
            os.write(slave_fd, key_frame)
            time.sleep(0.05)

            driver.run()
            _ = _read_all_nonblocking(slave_fd)

            trace = driver.get_decision_trace()
            accepts = [t for t in trace if t.get("decision") == "accept"]
            rejects = [t for t in trace if t.get("decision") == "reject"]

            assert len(accepts) == 0, (
                f"Key accepted while key_mutable=False: {accepts}"
            )
            key_mutable_rejects = [
                r for r in rejects if r.get("reason") == "key_not_mutable"
            ]
            assert len(key_mutable_rejects) >= 1, (
                f"Expected reject reason key_not_mutable, got trace: {trace}"
            )

        finally:
            os.close(slave_fd)
            transport.close()


class TestDriverProgressesLevelWithinBatch:
    """Three keys in one read batch must be accepted at levels 1, 2, 3."""

    def test_progresses_level_within_single_batch(self, tmp_path):
        from integration.wsl_closed_loop.pty_transport import PtyTransport
        from integration.wsl_closed_loop.referee_scenario_driver import (
            RefereeScenarioDriver,
        )

        master_fd, slave_fd = _open_pty_pair()
        try:
            transport = PtyTransport()
            transport.master_fd = master_fd
            transport.slave_path = os.ttyname(slave_fd)
            transport.pid = os.getpid()
            transport.start_identity = f"pid={transport.pid}"
            transport._setup_nonblocking()

            scenario = Scenario.from_dict(
                {
                    "events": [
                        {
                            "id": "match",
                            "at_ms": 0,
                            "phase": "in_match",
                            "game_progress": 4,
                            "radar_level": 1,
                            "key_mutable": True,
                            "referee_online": True,
                        },
                        {
                            "id": "ended",
                            "at_ms": 100,
                            "phase": "ended",
                            "game_progress": 5,
                            "radar_level": 0,
                            "key_mutable": False,
                            "referee_online": False,
                        },
                    ]
                }
            )
            driver = RefereeScenarioDriver(scenario, transport)

            os.write(
                slave_fd,
                encode_key_verification(radar_cmd=1, key_bytes=b"K1K1K1"),
            )
            os.write(
                slave_fd,
                encode_key_verification(radar_cmd=2, key_bytes=b"K2K2K2"),
            )
            os.write(
                slave_fd,
                encode_key_verification(radar_cmd=3, key_bytes=b"K3K3K3"),
            )
            time.sleep(0.05)

            driver.run()
            _ = _read_all_nonblocking(slave_fd)

            trace = driver.get_decision_trace()
            accepts = [t for t in trace if t.get("decision") == "accept"]

            assert len(accepts) == 3, (
                f"Expected 3 accepts (K1/K2/K3), got {len(accepts)}: {accepts}"
            )
            assert [a["level"] for a in accepts] == [1, 2, 3], (
                f"Expected levels [1, 2, 3], got {[a['level'] for a in accepts]}"
            )

            accepted_keys = [(a["level"], a["key"]) for a in accepts]
            assert (1, "K1K1K1") in accepted_keys, "K1K1K1 not accepted at L1"
            assert (2, "K2K2K2") in accepted_keys, "K2K2K2 not accepted at L2"
            assert (3, "K3K3K3") in accepted_keys, "K3K3K3 not accepted at L3"

        finally:
            os.close(slave_fd)
            transport.close()

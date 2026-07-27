"""Scenario-driven PTY referee simulator.

Drives a MatchEvent timeline through a Linux PTY, sending A5 game-state
and radar-info frames, parsing type-2 key verification responses from the
radar, and enforcing the referee acceptance rules from the design spec
(section 4.2 and section 6).

Frame extraction is implemented here (not in a5_codec.py) because the
codec module is a Task 6 deliverable that must not be modified.
"""

from __future__ import annotations

import struct
import time
from typing import Any, Dict, List, Optional, Tuple

from integration.wsl_closed_loop.a5_codec import (
    SOF,
    ROBOT_INTERACTION_CMD_ID,
    RECEIVER_ID_REFEREE,
    encode_game_state,
    encode_radar_info_0x020e,
    decode_0x0301,
)
from integration.wsl_closed_loop.pty_transport import PtyTransport
from integration.wsl_closed_loop.scenario import MatchEvent, Scenario


# ═══════════════════════════════════════════════════════════════════════════════
# Frame extraction — finds complete A5 frames in a raw byte buffer
# ═══════════════════════════════════════════════════════════════════════════════


def extract_complete_frames(
    buffer: bytes, start_offset: int = 0
) -> Tuple[List[bytes], int]:
    """Extract every complete A5 frame from a raw byte buffer.

    A5 frame format:
        | SOF | data_length (2 LE) | seq | CRC8 | cmd_id (2) | payload | CRC16 (2) |
        Total bytes = data_length + 9

    This function scans for 0xA5 markers starting at ``start_offset``
    and extracts frames that have all bytes available.  Incomplete
    trailing data is left in the buffer.

    Args:
        buffer: Raw byte buffer potentially containing multiple A5 frames.
        start_offset: Byte offset to start scanning from (for incremental reads).

    Returns:
        A tuple of (frames, consumed_bytes) where ``frames`` is the list
        of complete A5 frame byte sequences and ``consumed_bytes`` is the
        buffer position after the last extracted frame (including any gap
        bytes that were scanned).
    """
    frames: List[bytes] = []
    i = start_offset
    sof_byte = bytes([SOF])

    while i < len(buffer):
        # ── Find next SOF marker ──
        sof_idx = buffer.find(sof_byte, i)
        if sof_idx == -1:
            break

        # ── Need at least 5 header bytes ──
        if sof_idx + 5 > len(buffer):
            break

        # ── Read data_length (bytes 1-2, little-endian) ──
        data_length = struct.unpack("<H", buffer[sof_idx + 1: sof_idx + 3])[0]
        frame_size = data_length + 9

        # ── Check frame is complete ──
        if sof_idx + frame_size > len(buffer):
            break  # Incomplete — wait for more bytes

        frame = buffer[sof_idx: sof_idx + frame_size]
        frames.append(frame)
        i = sof_idx + frame_size

    return frames, i


# ═══════════════════════════════════════════════════════════════════════════════
# RefereeScenarioDriver
# ═══════════════════════════════════════════════════════════════════════════════


class RefereeScenarioDriver:
    """Drives a scenario through a PTY, simulating referee A5 behaviour.

    Reads a validated Scenario, walks the event timeline, sends the
    prescribed game-state and radar-info frames through the PTY master,
    processes incoming type-2 key-verification responses, enforces the
    referee acceptance rules, and records every decision.

    Acceptance rules (design spec sections 4.2, 6):
        0. Referee must have declared key_mutable=True in the latest 0x020E
        1. Must be type-2 (password_type == 2)
        2. Key must be exactly 6 alphanumeric ASCII characters
        3. receiver_id must be 0x8080
        4. Same (level, key_str) pair must not be accepted twice within 10 s
        5. On acceptance, the radar level is raised by 1 (capped at 3)
           and a new 0x020E frame is emitted

    Attributes:
        scenario: The validated referee match scenario.
        pty: The owned PTY transport for I/O.
        current_level: Last radar level sent via 0x020E.
        current_key_mutable: Last key_mutable flag sent via 0x020E.
        decision_trace: Every event transition and every accept/reject decision.
        accepted_keys: Map of (level, key_str) → acceptance timestamp.
    """

    MAX_LEVEL: int = 3
    DUPLICATE_WINDOW_S: float = 10.0

    def __init__(self, scenario: Scenario, pty: PtyTransport) -> None:
        self.scenario = scenario
        self.pty = pty
        self.current_level: int = 0
        self.current_key_mutable: bool = False
        self.decision_trace: List[Dict[str, Any]] = []
        self.accepted_keys: Dict[Tuple[int, str], float] = {}
        self._consumed_offset: int = 0

    # ── Main loop ──────────────────────────────────────────────────────

    def run(self) -> bool:
        """Execute the full scenario timeline.

        Iterates every MatchEvent in time order, sleeps until the
        event's logical timestamp, sends the prescribed frames, processes
        any pending radar responses, and records a decision-trace entry.

        A final drain pass reads any late-arriving responses.

        Returns:
            True if the timeline completed without internal errors.
        """
        start_time = time.monotonic()

        for event in self.scenario.events:
            # ── Wait until the event's logical time ──
            target_time = start_time + event.at_ms / 1000.0
            now = time.monotonic()
            if target_time > now:
                time.sleep(target_time - now)

            # ── Send frames ──
            self._send_game_state(event)
            self._send_radar_info(event)

            # ── Process incoming responses ──
            # Only poll the radar when the referee has declared key mutation
            # is permitted.  Keys that arrive while key_mutable is False are
            # left in the PTY buffer and evaluated on the next eligible event
            # or the final drain.
            if self.current_key_mutable:
                self._process_responses(time.monotonic())

            # ── Record transition ──
            self.decision_trace.append(
                {
                    "event_id": event.id,
                    "at_ms": event.at_ms,
                    "phase": event.phase.value,
                    "level": event.radar_level,
                    "key_mutable": event.key_mutable,
                }
            )

        # ── Final drain ──
        self._process_responses(time.monotonic(), drain=True)
        return True

    # ── Frame senders ──────────────────────────────────────────────────

    def _send_game_state(self, event: MatchEvent) -> None:
        """Build and send a 0x0001 game-state frame."""
        frame = encode_game_state(
            {
                "game_progress": event.game_progress,
                "stage_remain_time": 0,
            }
        )
        self.pty.write_frame(frame)

    def _send_radar_info(self, event: MatchEvent) -> None:
        """Build and send a 0x020E radar-info frame."""
        self.current_level = event.radar_level
        self.current_key_mutable = event.key_mutable
        frame = encode_radar_info_0x020e(
            level=event.radar_level,
            key_mutable=event.key_mutable,
        )
        self.pty.write_frame(frame)

    # ── Response processing ────────────────────────────────────────────

    def _process_responses(self, now: float, drain: bool = False) -> None:
        """Read from PTY, parse 0x0301 responses, and enforce acceptance rules.

        Only frames that have not been processed before (tracked via
        ``_consumed_offset``) are considered, preventing re-decoding of
        already-handled frames on every poll.

        Args:
            now: Current monotonic time for duplicate-window calculations.
            drain: If True, use a longer read timeout to catch late frames.
        """
        data = self.pty.read_available(timeout_ms=50 if not drain else 200)
        if not data:
            return

        # ── Extract only unprocessed A5 frames from the rx buffer ──
        buffer = bytes(self.pty.rx_buffer)
        frames, consumed = extract_complete_frames(buffer, self._consumed_offset)

        # SNAPSHOT level before processing — prevent level-rise from
        # affecting duplicate-check for subsequent frames in same batch
        batch_level = self.current_level

        for frame in frames:
            # Only process 0x0301 robot-interaction frames
            try:
                cmd_id = struct.unpack("<H", frame[5:7])[0]
            except (struct.error, IndexError):
                continue

            if cmd_id != ROBOT_INTERACTION_CMD_ID:
                continue

            # ── Decode the key-verification response ──
            try:
                decoded = decode_0x0301(frame)
            except ValueError:
                continue  # Malformed frame — skip

            # ── Mutability guard: the referee only accepts keys when the
            # most recent 0x020E radar-info frame declared key_mutable=True.
            if not self.current_key_mutable:
                self.decision_trace.append(
                    {
                        "decision": "reject",
                        "reason": "key_not_mutable",
                        "timestamp": now,
                    }
                )
                continue

            # ── Rule 1: must be type-2 ──
            password_type = decoded.get("password_type", 0)
            if password_type != 2:
                self.decision_trace.append(
                    {
                        "decision": "reject",
                        "reason": "not_type2",
                        "password_type": password_type,
                        "timestamp": now,
                    }
                )
                continue

            # ── Rule 1b: reject type-3 explicitly ──
            if password_type == 3:
                self.decision_trace.append(
                    {
                        "decision": "reject",
                        "reason": "not_type2",
                        "password_type": 3,
                        "timestamp": now,
                    }
                )
                continue

            # ── Rule 2: key must be exactly 6 alphanumeric chars ──
            key_bytes = decoded.get("key", b"")
            if len(key_bytes) != 6:
                self.decision_trace.append(
                    {
                        "decision": "reject",
                        "reason": "invalid_key_length",
                        "key_length": len(key_bytes),
                        "timestamp": now,
                    }
                )
                continue

            try:
                key_str = key_bytes.decode("ascii")
            except UnicodeDecodeError:
                self.decision_trace.append(
                    {
                        "decision": "reject",
                        "reason": "invalid_key_chars",
                        "timestamp": now,
                    }
                )
                continue

            if not key_str.isalnum():
                self.decision_trace.append(
                    {
                        "decision": "reject",
                        "reason": "invalid_key_chars",
                        "key": key_str,
                        "timestamp": now,
                    }
                )
                continue

            # ── Rule 3: receiver_id must be 0x8080 ──
            if decoded.get("receiver_id") != RECEIVER_ID_REFEREE:
                self.decision_trace.append(
                    {
                        "decision": "reject",
                        "reason": "wrong_receiver",
                        "receiver_id": decoded.get("receiver_id"),
                        "timestamp": now,
                    }
                )
                continue

            # ── Rule 4: 10-second duplicate window ──
            level = batch_level
            key_tuple = (level, key_str)
            if key_tuple in self.accepted_keys:
                last_time = self.accepted_keys[key_tuple]
                if now - last_time < self.DUPLICATE_WINDOW_S:
                    self.decision_trace.append(
                        {
                            "decision": "reject",
                            "reason": "duplicate_within_10s",
                            "level": level,
                            "key": key_str,
                            "last_accepted_at": last_time,
                            "timestamp": now,
                        }
                    )
                    continue

            # ── ACCEPT — record and emit level rise ──
            self.accepted_keys[key_tuple] = now
            new_level = min(level + 1, self.MAX_LEVEL)

            self.decision_trace.append(
                {
                    "decision": "accept",
                    "level": level,
                    "key": key_str,
                    "new_level": new_level,
                    "timestamp": now,
                }
            )

            self._emit_level_rise(new_level)
            # Subsequent keys in the same read batch must be checked against
            # the newly promoted level, not the snapshot taken at batch start.
            batch_level = self.current_level

        # ── Advance consumed offset past all processed frames ──
        self._consumed_offset = consumed

    def _emit_level_rise(self, new_level: int) -> None:
        """Emit a 0x020E radar-info frame with an increased level.

        The new frame carries key_mutable=True per the spec requirement
        that level promotions enable key mutation.
        """
        self.current_level = new_level
        self.current_key_mutable = True
        frame = encode_radar_info_0x020e(
            level=new_level,
            key_mutable=True,
        )
        self.pty.write_frame(frame)

    # ── Public accessors ───────────────────────────────────────────────

    def get_decision_trace(self) -> List[Dict[str, Any]]:
        """Return the complete decision trace.

        Each entry is a dict with at minimum a ``decision`` key
        (``"accept"`` or ``"reject"``) plus contextual fields.
        """
        return self.decision_trace


# ═══════════════════════════════════════════════════════════════════════════════
# Standalone entry point — runnable as a subprocess by the Orchestrator
# ═══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(
        description="PTY referee scenario driver (standalone subprocess)"
    )
    parser.add_argument(
        "--scenario", required=True,
        help="Path to scenario YAML file"
    )
    parser.add_argument(
        "--pty-device",
        help="Path to PTY slave device (e.g., /dev/pts/N). Required unless --master-fd is given."
    )
    parser.add_argument(
        "--master-fd", type=int, default=-1,
        help="PTY master file descriptor (for pre-allocated PTY pairs)"
    )
    parser.add_argument(
        "--ros-domain-id", type=int, default=42,
        help="ROS domain ID"
    )
    args = parser.parse_args()

    import os
    os.environ["ROS_DOMAIN_ID"] = str(args.ros_domain_id)

    from pathlib import Path
    from integration.wsl_closed_loop.scenario import Scenario
    from integration.wsl_closed_loop.pty_transport import PtyTransport

    scenario_path = Path(args.scenario)
    if not scenario_path.exists():
        print(f"ERROR: Scenario file not found: {scenario_path}", file=sys.stderr)
        sys.exit(1)

    scenario = Scenario.load(scenario_path)

    if args.master_fd >= 0 and args.pty_device:
        pty = PtyTransport(master_fd=args.master_fd, slave_path=args.pty_device)
    elif args.pty_device:
        pty = PtyTransport()
        pty.open()
        if pty.slave_path != args.pty_device:
            print(f"WARNING: PTY slave mismatch: opened {pty.slave_path}, expected {args.pty_device}", file=sys.stderr)
    else:
        pty = PtyTransport()
        pty.open()

    driver = RefereeScenarioDriver(scenario, pty)

    print(f"RefereeScenarioDriver starting — scenario: {scenario_path.name}")
    success = driver.run()

    if success:
        # Dump decision trace to stdout for evidence collection
        import json
        trace = driver.get_decision_trace()
        print(json.dumps(trace, indent=2))
        print("RefereeScenarioDriver completed successfully")
        sys.exit(0)
    else:
        print("RefereeScenarioDriver failed", file=sys.stderr)
        sys.exit(1)

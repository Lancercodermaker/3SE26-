"""Fast RadarContractSimulator — reads scenarios and produces RadarContext directly.

This is the "fast path" that bypasses PTY/A5 encoding. It reads the same YAML
scenarios as RefereeScenarioDriver and produces the same logical context sequence.

The contract: for any given Scenario,
  canonical(RadarContractSimulator(scenario).run())
  == canonical(protocol_slice_trace)

where protocol_slice_trace is the context sequence observed from a real (or
recorded) referee through the A5/PTY path (verified in Task 11).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

from .context_trace import ContextEvent
from .scenario import Phase, Scenario


# ── Internal simulation types ────────────────────────────────────────


@dataclass
class RadarContext:
    """Simulated RadarContext matching the ROS message fields the receiver expects.

    This is a simplified, ROS-free model of the fields consumed by
    CompetitionController.update_context(). It is NOT the same as the
    sdr_receiver_py_wrapper.sdr_receiver_py_wrapper.competition_controller.RadarContext
    dataclass — that class carries additional ROS-specific fields.
    """

    referee_online: bool = False
    game_progress: int = 0
    radar_level: int = 0
    key_mutable: bool = False
    active_level: int = 0


@dataclass
class JamCode:
    """Simulated JamCode output for parity checking.

    Mirrors the fields produced by the real CompetitionController when
    it accepts a decoded key and publishes on /sdr/jam_code.
    """

    command_id: int = 0
    valid: bool = False
    level: int = 0
    team: str = ""
    target: str = ""
    key: List[int] = field(default_factory=list)
    key_mutable: bool = False


# ── Simulator ─────────────────────────────────────────────────────────


class RadarContractSimulator:
    """Reads a Scenario and produces the expected RadarContext + JamCode sequence.

    Usage::

        scenario = Scenario.load(Path("scenarios/compressed_full_match.yaml"))
        sim = RadarContractSimulator(scenario)
        trace = sim.run()              # -> List[ContextEvent]
        jam_codes = sim.get_jam_codes()  # -> List[JamCode]
    """

    def __init__(self, scenario: Scenario) -> None:
        self.scenario = scenario
        self._context_trace: List[ContextEvent] = []
        self._jam_code_trace: List[JamCode] = []

    # ── Public API ─────────────────────────────────────────────────

    def run(self) -> List[ContextEvent]:
        """Walk the scenario events and produce the canonical context trace.

        Returns:
            List of ContextEvent, one per scenario event, with key_sent
            set to True whenever a JamCode was produced for that event.
        """
        self._context_trace.clear()
        self._jam_code_trace.clear()

        for event in self.scenario.events:
            # Determine whether this event produces a JamCode
            key_sent = self._should_send_jamcode(event)

            if key_sent:
                jam = JamCode(
                    command_id=0,
                    valid=True,
                    level=event.radar_level,
                    team="blue",
                    target="all",
                    key=[ord(c) for c in (event.key or "")],
                    key_mutable=event.key_mutable,
                )
                self._jam_code_trace.append(jam)

            # Record canonical trace event
            ctx_event = ContextEvent(
                event_id=event.id,
                phase=event.phase.value,
                game_progress=event.game_progress,
                radar_level=event.radar_level,
                key_mutable=event.key_mutable,
                referee_online=event.referee_online,
                key=event.key,
                key_sent=key_sent,
            )
            self._context_trace.append(ctx_event)

        return self._context_trace

    def get_jam_codes(self) -> List[JamCode]:
        """Return the accumulated JamCode sequence from the last run()."""
        return list(self._jam_code_trace)

    # ── Internal helpers ───────────────────────────────────────────

    @staticmethod
    def _should_send_jamcode(event) -> bool:
        """Return True if the event should trigger a JamCode publication.

        Conditions (mirrors CompetitionController._should_publish gate):
          1. In-match phase (the only phase where keys can be sent)
          2. key_mutable is True (referee allows key mutation)
          3. game_progress == 4 (match is active)
          4. NOT forbidden_key_send (the scenario explicitly blocks sending)
          5. key is provided (there's something to send)
        """
        if event.phase != Phase.in_match:
            return False
        if not event.key_mutable:
            return False
        if event.game_progress != 4:
            return False
        if event.forbidden_key_send:
            return False
        if event.key is None:
            return False
        return True

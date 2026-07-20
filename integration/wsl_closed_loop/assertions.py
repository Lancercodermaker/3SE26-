"""Machine-verifiable assertions for closed-loop evidence.

Each function returns a dict with keys:
  - pass: bool — whether the assertion passed
  - assertion: str — human-readable assertion name
  - detail: str — human-readable explanation of the result

These assertions are the sole pass/fail authority for a closed-loop run.
No log-based heuristics or manual judgement replaces them.
"""

from __future__ import annotations

from typing import Any, Dict, List


def assert_zero_jamcode_pregame(trace: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Assert that no JamCode was sent during pregame phases.

    Pregame phases (offline, pregame_self_check, pregame_ready) must have
    zero JamCode publications. Only in_match events may produce JamCodes.

    Args:
        trace: List of dicts, each with at minimum 'phase' and 'key_sent' keys.

    Returns:
        Assertion result dict.
    """
    pregame_phases = {"offline", "pregame_self_check", "pregame_ready"}
    violations: List[str] = []
    for i, entry in enumerate(trace):
        phase = entry.get("phase", "")
        key_sent = entry.get("key_sent", False)
        if phase in pregame_phases and key_sent:
            violations.append(
                f"index {i}: phase={phase}, key_sent=True "
                f"(event_id={entry.get('event_id', '?')})"
            )
    if violations:
        return {
            "pass": False,
            "assertion": "assert_zero_jamcode_pregame",
            "detail": f"JamCode sent during pregame at {len(violations)} event(s): "
            + "; ".join(violations),
        }
    return {
        "pass": True,
        "assertion": "assert_zero_jamcode_pregame",
        "detail": "No JamCode sent during pregame phases",
    }


def assert_exact_key_send_count(
    trace: List[Dict[str, Any]], expected: int
) -> Dict[str, Any]:
    """Assert the exact number of key-send operations.

    Counts every event where key_sent is True (JamCode published).

    Args:
        trace: List of dicts with 'key_sent' key.
        expected: Exact expected count.

    Returns:
        Assertion result dict.
    """
    actual = sum(1 for entry in trace if entry.get("key_sent", False))
    if actual != expected:
        return {
            "pass": False,
            "assertion": "assert_exact_key_send_count",
            "detail": f"Expected {expected} key sends, got {actual}",
        }
    return {
        "pass": True,
        "assertion": "assert_exact_key_send_count",
        "detail": f"Key send count matches expected: {actual}",
    }


def assert_level_progression(
    trace: List[Dict[str, Any]], expected_levels: List[int]
) -> Dict[str, Any]:
    """Assert that radar level progresses through expected sequence.

    Extracts the radar_level from each event and checks that the
    expected_levels appear in order (allowing skips for non-changing events).

    Args:
        trace: List of dicts with 'radar_level' key.
        expected_levels: Ordered list of expected radar levels (e.g. [0,3,1,1,2,3,0]).

    Returns:
        Assertion result dict.
    """
    # Extract level sequence, collapsing consecutive duplicates
    actual_levels: List[int] = []
    last_level: int | None = None
    for entry in trace:
        level = entry.get("radar_level", 0)
        if level != last_level:
            actual_levels.append(level)
            last_level = level

    if len(actual_levels) < len(expected_levels):
        return {
            "pass": False,
            "assertion": "assert_level_progression",
            "detail": (
                f"Level sequence too short: expected {len(expected_levels)} "
                f"levels {expected_levels}, got {len(actual_levels)} levels {actual_levels}"
            ),
        }

    # Check that expected_levels is a subsequence (in order, possibly with gaps)
    expected_idx = 0
    actual_idx = 0
    while expected_idx < len(expected_levels) and actual_idx < len(actual_levels):
        if actual_levels[actual_idx] == expected_levels[expected_idx]:
            expected_idx += 1
        actual_idx += 1

    if expected_idx != len(expected_levels):
        return {
            "pass": False,
            "assertion": "assert_level_progression",
            "detail": (
                f"Expected level progression {expected_levels} not found in "
                f"actual {actual_levels}"
            ),
        }
    return {
        "pass": True,
        "assertion": "assert_level_progression",
        "detail": (
            f"Level progression verified: expected {expected_levels} "
            f"found in {actual_levels}"
        ),
    }


def assert_no_post_end_output(trace: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Assert that no JamCode was sent after the match ended.

    Once the 'ended' phase appears, all subsequent events must have
    key_sent=False.

    Args:
        trace: List of dicts with 'phase' and 'key_sent' keys.

    Returns:
        Assertion result dict.
    """
    ended_seen = False
    violations: List[str] = []
    for i, entry in enumerate(trace):
        phase = entry.get("phase", "")
        if phase == "ended":
            ended_seen = True
        if ended_seen and entry.get("key_sent", False):
            violations.append(
                f"index {i}: phase={phase}, key_sent=True "
                f"(event_id={entry.get('event_id', '?')})"
            )
    if not ended_seen:
        return {
            "pass": False,
            "assertion": "assert_no_post_end_output",
            "detail": "Never reached 'ended' phase — trace may be incomplete",
        }
    if violations:
        return {
            "pass": False,
            "assertion": "assert_no_post_end_output",
            "detail": f"JamCode sent after match end at {len(violations)} event(s): "
            + "; ".join(violations),
        }
    return {
        "pass": True,
        "assertion": "assert_no_post_end_output",
        "detail": "No JamCode sent after match ended",
    }


def assert_game_progress_sequence(
    trace: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Assert that game_progress never decreases (monotonically non-decreasing).

    Args:
        trace: List of dicts with 'game_progress' key.

    Returns:
        Assertion result dict.
    """
    prev = -1
    for i, entry in enumerate(trace):
        curr = entry.get("game_progress", 0)
        if curr < prev:
            return {
                "pass": False,
                "assertion": "assert_game_progress_sequence",
                "detail": (
                    f"game_progress decreased at index {i}: "
                    f"{prev} → {curr} (event_id={entry.get('event_id', '?')})"
                ),
            }
        prev = curr
    return {
        "pass": True,
        "assertion": "assert_game_progress_sequence",
        "detail": "game_progress is monotonically non-decreasing",
    }


def assert_referee_online_during_match(
    trace: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Assert that referee_online is True during active gameplay phases.

    offline and ended phases may have referee_online=False.
    All active phases (pregame_self_check, pregame_ready, in_match)
    must have referee_online=True.

    Args:
        trace: List of dicts with 'phase' and 'referee_online' keys.

    Returns:
        Assertion result dict.
    """
    active_phases = {"pregame_self_check", "pregame_ready", "in_match"}
    violations: List[str] = []
    for i, entry in enumerate(trace):
        phase = entry.get("phase", "")
        referee_online = entry.get("referee_online", False)
        if phase in active_phases and not referee_online:
            violations.append(
                f"index {i}: phase={phase}, referee_online=False "
                f"(event_id={entry.get('event_id', '?')})"
            )
    if violations:
        return {
            "pass": False,
            "assertion": "assert_referee_online_during_match",
            "detail": f"Referee offline during active phase at {len(violations)} event(s): "
            + "; ".join(violations),
        }
    return {
        "pass": True,
        "assertion": "assert_referee_online_during_match",
        "detail": "Referee online during all active phases",
    }


def run_all_assertions(
    trace: List[Dict[str, Any]],
    expected_key_count: int | None = None,
    expected_levels: List[int] | None = None,
) -> List[Dict[str, Any]]:
    """Run the standard assertion suite and return all results.

    This is the entry point called by the evidence collector. It runs
    every machine-verifiable assertion and returns the complete list.

    Args:
        trace: The context trace (list of dicts with phase, key_sent,
               radar_level, game_progress, referee_online keys).
        expected_key_count: If provided, check exact key send count.
        expected_levels: If provided, check level progression.

    Returns:
        List of assertion result dicts, each with pass, assertion, detail.
    """
    results: List[Dict[str, Any]] = [
        assert_zero_jamcode_pregame(trace),
        assert_no_post_end_output(trace),
        assert_game_progress_sequence(trace),
        assert_referee_online_during_match(trace),
    ]
    if expected_key_count is not None:
        results.append(assert_exact_key_send_count(trace, expected_key_count))
    if expected_levels is not None:
        results.append(assert_level_progression(trace, expected_levels))
    return results


def assertions_pass(results: List[Dict[str, Any]]) -> bool:
    """Return True if ALL assertions passed."""
    return all(result["pass"] for result in results)

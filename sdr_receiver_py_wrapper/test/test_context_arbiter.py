import ast
import importlib
import inspect
import json
from pathlib import Path

import pytest

from sdr_receiver_py_wrapper.competition_controller import (
    CompetitionController,
    RadarContext,
)
from sdr_receiver_py_wrapper.context_arbiter import ContextArbiter, Observation


PACKAGE_ROOT = Path(__file__).resolve().parents[1]
RECEIVER_SOURCE = PACKAGE_ROOT / "sdr_receiver_py_wrapper" / "receiver_node.py"
COMPETITION_CONFIG = PACKAGE_ROOT / "config" / "competition_receiver.yaml"
COMPETITION_LAUNCH = PACKAGE_ROOT / "launch" / "competition_receiver.launch.py"


def obs(level, *, source="/judge/radar_context", self_id=9, progress=4, t=0.0):
    return Observation(source, self_id, 2, 0x20 | (level << 3), level, True, progress, 400, t)


def assert_rejected_decision(result, reason, *, level):
    assert result.accepted is False
    assert result.target_changed is False
    assert result.reason == reason
    assert result.level == level
    assert result.target is None


def assert_stable_decision(result, level, *, changed=True):
    assert result.accepted is True
    assert result.target_changed is changed
    assert result.reason == "stable_level"
    assert result.level == level
    assert result.target == f"L{level}"


def test_diagnostic_source_cannot_override_authority():
    arbiter = ContextArbiter("/judge/radar_context", stable_count=3, stable_sec=1.0)
    pending = arbiter.observe(obs(1, t=0.0))
    assert not pending.accepted
    assert pending.reason == "level_not_stable"
    assert pending.level is None
    assert pending.target is None
    assert not arbiter.observe(obs(1, t=0.4)).accepted
    initial = arbiter.observe(obs(1, t=1.1))
    assert initial.accepted
    assert initial.target_changed
    assert initial.reason == "stable_level"
    assert initial.level == 1
    assert initial.target == "L1"
    result = arbiter.observe(obs(3, source="/match_info", self_id=109, t=5.0))
    assert not result.accepted
    assert result.reason == "diagnostic_source"
    assert result.level == 1
    assert arbiter.accepted_level == 1
    assert arbiter.own_team == "RED"


def test_level_requires_count_and_duration_then_can_return_lower():
    arbiter = ContextArbiter("/judge/radar_context", stable_count=3, stable_sec=1.0)
    assert not arbiter.observe(obs(1, t=0.0)).target_changed
    assert not arbiter.observe(obs(1, t=0.4)).target_changed
    assert arbiter.observe(obs(1, t=1.1)).target == "L1"
    assert not arbiter.observe(obs(3, t=2.0)).target_changed
    assert not arbiter.observe(obs(3, t=2.4)).target_changed
    assert arbiter.observe(obs(3, t=3.1)).target == "L3"
    first_lower = arbiter.observe(obs(1, t=4.0))
    assert_rejected_decision(first_lower, "level_not_stable", level=3)
    second_lower = arbiter.observe(obs(1, t=4.4))
    assert_rejected_decision(second_lower, "level_not_stable", level=3)
    stable_lower = arbiter.observe(obs(1, t=5.1))
    assert_stable_decision(stable_lower, 1, changed=True)


@pytest.mark.parametrize(
    "times",
    [
        pytest.param((0.0, 0.1, 0.2), id="count_without_duration"),
        pytest.param((0.0, 1.1), id="duration_without_count"),
    ],
)
def test_level_requires_count_and_duration_independently(times):
    arbiter = ContextArbiter("/judge/radar_context", stable_count=3, stable_sec=1.0)
    results = [arbiter.observe(obs(1, t=t)) for t in times]

    assert_rejected_decision(results[-1], "level_not_stable", level=None)


def test_level_change_resets_candidate_window():
    arbiter = ContextArbiter("/judge/radar_context", stable_count=3, stable_sec=1.0)
    assert_rejected_decision(
        arbiter.observe(obs(1, t=0.0)), "level_not_stable", level=None
    )
    assert_rejected_decision(
        arbiter.observe(obs(1, t=0.4)), "level_not_stable", level=None
    )
    assert_rejected_decision(
        arbiter.observe(obs(3, t=0.5)), "level_not_stable", level=None
    )
    assert_rejected_decision(
        arbiter.observe(obs(1, t=0.6)), "level_not_stable", level=None
    )
    assert_rejected_decision(
        arbiter.observe(obs(1, t=1.2)), "level_not_stable", level=None
    )
    assert_stable_decision(arbiter.observe(obs(1, t=1.7)), 1, changed=True)


@pytest.mark.parametrize(
    ("rejected_observation", "reason"),
    [
        pytest.param(
            obs(2, source="/match_info", t=0.5),
            "diagnostic_source",
            id="diagnostic_source",
        ),
        pytest.param(
            obs(2, self_id=176, t=0.5),
            "invalid_radar_id",
            id="invalid_radar_id",
        ),
        pytest.param(
            obs(2, progress=2, t=0.5),
            "prematch_observation",
            id="prematch_observation",
        ),
        pytest.param(obs(4, t=0.5), "invalid_level", id="invalid_level"),
    ],
)
def test_rejected_observation_does_not_advance_or_clear_candidate(
    rejected_observation, reason
):
    arbiter = ContextArbiter("/judge/radar_context", stable_count=3, stable_sec=1.0)
    assert_rejected_decision(
        arbiter.observe(obs(2, t=0.0)), "level_not_stable", level=None
    )

    rejected = arbiter.observe(rejected_observation)
    assert_rejected_decision(rejected, reason, level=None)

    second_candidate = arbiter.observe(obs(2, t=1.1))
    assert_rejected_decision(second_candidate, "level_not_stable", level=None)
    third_candidate = arbiter.observe(obs(2, t=1.2))
    assert_stable_decision(third_candidate, 2, changed=True)


def test_invalid_level_does_not_change_accepted_state():
    arbiter = ContextArbiter("/judge/radar_context", stable_count=3, stable_sec=1.0)
    arbiter.observe(obs(1, t=0.0))
    arbiter.observe(obs(1, t=0.4))
    accepted = arbiter.observe(obs(1, t=1.1))
    assert accepted.accepted
    assert accepted.level == 1

    result = arbiter.observe(obs(4, t=2.0))

    assert not result.accepted
    assert not result.target_changed
    assert result.reason == "invalid_level"
    assert result.level == 1
    assert result.target is None
    assert arbiter.accepted_level == 1


def test_invalid_self_id_never_flips_team():
    arbiter = ContextArbiter("/judge/radar_context", stable_count=3, stable_sec=1.0)
    arbiter.observe(obs(1, self_id=9, t=0.0))
    result = arbiter.observe(obs(1, self_id=176, t=1.0))
    assert not result.accepted
    assert result.reason == "invalid_radar_id"
    assert arbiter.own_team == "RED"


def test_prematch_l3_is_logged_but_does_not_retune():
    arbiter = ContextArbiter("/judge/radar_context", stable_count=3, stable_sec=1.0)
    observations = [obs(1, progress=2, t=0.0)]
    observations.extend(obs(3, progress=2, t=t) for t in (1.0, 2.0, 3.0, 4.0))

    for observation in observations:
        result = arbiter.observe(observation)
        assert result.accepted is False
        assert result.target_changed is False
        assert result.reason == "prematch_observation"
        assert result.level is None

    assert arbiter.accepted_level is None


def test_decision_version_only_advances_for_accepted_context():
    arbiter = ContextArbiter("/judge/radar_context", stable_count=2, stable_sec=1.0)

    pending = arbiter.observe(obs(1, t=0.0))
    assert getattr(pending, "context_version", None) == 0
    diagnostic = arbiter.observe(obs(3, source="/match_info", t=0.5))
    assert getattr(diagnostic, "context_version", None) == 0
    accepted = arbiter.observe(obs(1, t=1.0))
    assert accepted.accepted is True
    assert accepted.target_changed is True
    assert getattr(accepted, "context_version", None) == 1
    invalid = arbiter.observe(obs(2, self_id=176, t=2.0))
    assert invalid.accepted is False
    assert getattr(invalid, "context_version", None) == 1
    # Same level accepted again without transition → version stays
    unchanged = arbiter.observe(obs(1, t=2.1))
    assert unchanged.accepted is True
    assert unchanged.target_changed is False
    assert getattr(unchanged, "context_version", None) == 1


def test_lock_team_after_start_is_a_constructor_option_and_blocks_flip():
    assert "lock_team_after_start" in inspect.signature(ContextArbiter).parameters
    arbiter = ContextArbiter(
        "/judge/radar_context",
        stable_count=1,
        stable_sec=0.0,
        lock_team_after_start=True,
    )
    accepted = arbiter.observe(obs(1, self_id=9, progress=4, t=0.0))
    assert accepted.accepted is True
    assert arbiter.own_team == "RED"

    rejected = arbiter.observe(obs(3, self_id=109, progress=4, t=1.0))

    assert_rejected_decision(rejected, "team_locked", level=1)
    assert rejected.context_version == 1
    assert arbiter.own_team == "RED"
    assert arbiter.accepted_level == 1


def test_team_can_change_when_lock_is_disabled():
    arbiter = ContextArbiter(
        "/judge/radar_context",
        stable_count=1,
        stable_sec=0.0,
        lock_team_after_start=False,
    )
    assert arbiter.observe(obs(1, self_id=9, progress=4, t=0.0)).accepted

    changed = arbiter.observe(obs(3, self_id=109, progress=4, t=1.0))

    assert changed.accepted is True
    assert changed.context_version == 2
    assert arbiter.own_team == "BLUE"
    assert arbiter.accepted_level == 3


def test_structured_decision_log_has_stable_required_fields():
    module = importlib.import_module("sdr_receiver_py_wrapper.context_arbiter")
    formatter = getattr(module, "format_context_decision_log", None)
    assert callable(formatter)
    arbiter = ContextArbiter("/judge/radar_context", stable_count=1, stable_sec=0.0)
    observation = obs(1, t=2.5)
    decision = arbiter.observe(observation)

    payload = json.loads(formatter(observation, decision))

    assert payload == {
        "accepted": True,
        "context_version": 1,
        "raw": {
            "game_progress": 4,
            "jam_level": 1,
            "key_mutable": True,
            "match_time": 400,
            "radar_info_raw": 40,
            "self_color": 2,
            "self_id": 9,
        },
        "reason": "stable_level",
        "source": "/judge/radar_context",
        "target_changed": True,
    }


def _resolve_receiver_target(decision, controller_target):
    module = importlib.import_module("sdr_receiver_py_wrapper.context_arbiter")
    resolver = getattr(module, "resolve_receiver_target", None)
    assert callable(resolver), "receiver target resolver is missing"
    return resolver(decision, controller_target)


def _controller_context(observation):
    return RadarContext(
        self_id=observation.self_id,
        self_color=observation.self_color,
        radar_info_raw=observation.radar_info_raw,
        jam_level=observation.jam_level,
        key_mutable=observation.key_mutable,
        game_progress=observation.game_progress,
        match_time=observation.match_time,
        referee_online=True,
        source=observation.source,
    )


def test_controller_clamp_owns_effective_receiver_target():
    arbiter = ContextArbiter("/judge/radar_context", stable_count=1, stable_sec=0.0)
    controller = CompetitionController(max_jam_break_level=2)
    observation = obs(3, t=0.0)
    arbiter_decision = arbiter.observe(observation)
    controller_decision = controller.update_context(_controller_context(observation))

    assert arbiter_decision.target == "L3"
    assert controller_decision.target == "L2"
    assert _resolve_receiver_target(arbiter_decision, controller_decision.target) == "L2"


def test_controller_info_state_absorbs_lower_context_target():
    arbiter = ContextArbiter("/judge/radar_context", stable_count=1, stable_sec=0.0)
    controller = CompetitionController(max_jam_break_level=3)
    l3 = obs(3, t=0.0)
    assert arbiter.observe(l3).target == "L3"
    assert controller.update_context(_controller_context(l3)).target == "L3"
    info = controller.handle_jam_key(level=3, key=b"ABCDEF")
    assert info.target == "INFO"

    lower = obs(1, t=1.0)
    arbiter_decision = arbiter.observe(lower)
    controller_decision = controller.update_context(_controller_context(lower))

    assert arbiter_decision.accepted and arbiter_decision.target_changed
    assert controller_decision.target is None
    assert _resolve_receiver_target(arbiter_decision, controller_decision.target) is None


@pytest.mark.parametrize(
    ("configured", "legacy", "expected", "used_legacy"),
    [
        pytest.param("", "", "/judge/radar_context", False, id="built_in_default"),
        pytest.param("", "/legacy/context", "/legacy/context", True, id="legacy_only"),
        pytest.param("/new/context", "", "/new/context", False, id="new_only"),
        pytest.param(
            "/new/context",
            "/legacy/context",
            "/new/context",
            False,
            id="new_wins",
        ),
    ],
)
def test_context_authority_precedence(configured, legacy, expected, used_legacy):
    module = importlib.import_module("sdr_receiver_py_wrapper.context_arbiter")
    resolver = getattr(module, "resolve_context_authority", None)
    assert callable(resolver), "context authority resolver is missing"

    assert resolver(configured, legacy) == (expected, used_legacy)


def _launch_contract(source: str):
    tree = ast.parse(source)
    defaults = {}
    bindings = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id == "DeclareLaunchArgument":
            if not node.args or not isinstance(node.args[0], ast.Constant):
                continue
            default = next(
                (
                    kw.value.value
                    for kw in node.keywords
                    if kw.arg == "default_value"
                    and isinstance(kw.value, ast.Constant)
                ),
                None,
            )
            defaults[node.args[0].value] = default
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values):
            if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
                continue
            launch_configurations = [
                child.args[0].value
                for child in ast.walk(value)
                if isinstance(child, ast.Call)
                and isinstance(child.func, ast.Name)
                and child.func.id == "LaunchConfiguration"
                and child.args
                and isinstance(child.args[0], ast.Constant)
            ]
            if launch_configurations:
                bindings[key.value] = launch_configurations[0]
    return defaults, bindings


def test_competition_launch_exposes_and_wires_context_parameters():
    defaults, bindings = _launch_contract(
        COMPETITION_LAUNCH.read_text(encoding="utf-8")
    )

    assert defaults["context_authority_topic"] == ""
    assert defaults["context_topic"] == ""
    assert defaults["context_stable_count"] == "3"
    assert defaults["context_stable_sec"] == "1.0"
    assert defaults["lock_team_after_start"] == "true"
    for parameter in (
        "context_authority_topic",
        "context_topic",
        "context_stable_count",
        "context_stable_sec",
        "lock_team_after_start",
    ):
        assert bindings[parameter] == parameter


def _resolve_diagnostic_values(**values):
    module = importlib.import_module("sdr_receiver_py_wrapper.context_arbiter")
    resolver = getattr(module, "resolve_diagnostic_values", None)
    assert callable(resolver), "diagnostic value resolver is missing"
    return resolver(**values)


def test_diagnostic_cache_preserves_explicit_zero_and_false_values():
    assert _resolve_diagnostic_values(
        radar_info_raw=0x38,
        jam_level=0,
        key_mutable=False,
        referee_online=False,
        match_time=400,
    ) == (0, False, False)


def test_diagnostic_cache_derives_only_unknown_values():
    assert _resolve_diagnostic_values(
        radar_info_raw=0x38,
        jam_level=None,
        key_mutable=None,
        referee_online=None,
        match_time=400,
    ) == (3, True, True)


def _method_source(source: str, method_name: str) -> str:
    tree = ast.parse(source)
    receiver_class = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "SdrReceiverPyWrapperNode"
    )
    for node in receiver_class.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == method_name:
            return ast.get_source_segment(source, node) or ""
    raise AssertionError(f"method {method_name} not found")


def test_receiver_routes_authority_and_diagnostics_through_one_arbiter_entry():
    source = RECEIVER_SOURCE.read_text(encoding="utf-8")

    assert "self.context_authority_topic" in source
    assert "ContextArbiter(" in source
    assert "self.context_authority_topic," in _method_source(source, "__init__")
    assert "self._observe_context(" in _method_source(source, "_on_radar_context")
    assert "self._observe_context(" in _method_source(source, "_on_match_info")
    assert "self._observe_context(" in _method_source(
        source, "_publish_fallback_context_if_ready"
    )
    fallback_entry = _method_source(source, "_publish_fallback_context_if_ready")
    assert "if self_id == 0" not in fallback_entry
    assert "resolve_diagnostic_values(" in fallback_entry
    node_init = _method_source(source, "__init__")
    assert "self._fallback_jam_level = None" in node_init
    assert "self._fallback_key_mutable = None" in node_init
    assert "self._fallback_referee_online = None" in node_init
    arbiter_entry = _method_source(source, "_observe_context")
    assert "format_context_decision_log" in arbiter_entry
    assert "if decision.accepted and decision.target_changed:" in arbiter_entry
    assert "controller_decision.target," in arbiter_entry
    assert "self._set_receiver_target_or_profile(" in arbiter_entry


def test_competition_config_enables_authority_stability_and_team_lock():
    source = COMPETITION_CONFIG.read_text(encoding="utf-8")

    assert "context_authority_topic: /judge/radar_context" in source
    assert "context_stable_count: 3" in source
    assert "context_stable_sec: 1.0" in source
    assert "lock_team_after_start: true" in source


# ── Context version transition tests ──────────────────────────────────


def test_context_version_increments_on_level_change():
    """context_version increments when active_level (jam_level) changes."""
    arbiter = ContextArbiter("/judge/radar_context", stable_count=1, stable_sec=0.0)
    first = arbiter.observe(obs(1, progress=4, t=0.0))
    assert first.accepted is True
    assert first.context_version == 1

    second = arbiter.observe(obs(2, progress=4, t=1.0))
    assert second.accepted is True
    assert second.target_changed is True
    assert second.context_version == 2


def test_context_version_increments_on_game_progress_transition():
    """context_version increments when game_progress changes (phase transition)."""
    arbiter = ContextArbiter("/judge/radar_context", stable_count=1, stable_sec=0.0)
    # In-match observation
    first = arbiter.observe(obs(1, progress=4, t=0.0))
    assert first.accepted is True
    assert first.context_version == 1

    # Game progress changes (e.g., match end) — rejected but version changes
    ended = arbiter.observe(obs(1, progress=5, t=1.0))
    assert ended.accepted is False
    assert ended.context_version != first.context_version


def test_context_version_stable_on_same_state():
    """context_version does NOT increment when same level is re-accepted."""
    arbiter = ContextArbiter("/judge/radar_context", stable_count=1, stable_sec=0.0)
    first = arbiter.observe(obs(1, progress=4, t=0.0))
    assert first.accepted is True
    assert first.context_version == 1

    # Same level, same game_progress → no change
    second = arbiter.observe(obs(1, progress=4, t=1.0))
    assert second.accepted is True
    assert second.target_changed is False
    assert second.context_version == 1


def test_context_version_is_exposed_as_property():
    """context_version must be accessible as a property (not just attribute)."""
    arbiter = ContextArbiter("/judge/radar_context", stable_count=1, stable_sec=0.0)
    assert isinstance(arbiter.context_version, int)
    assert arbiter.context_version == 0

    arbiter.observe(obs(1, progress=4, t=0.0))
    assert arbiter.context_version == 1

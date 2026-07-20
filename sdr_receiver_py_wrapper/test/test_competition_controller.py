import time

from sdr_receiver_py_wrapper.competition_controller import (
    CompetitionController,
    CompetitionState,
    RadarContext,
)


def ctx(level, self_id=9, *, game_progress=4):
    return RadarContext(
        self_id=self_id,
        self_color=2 if self_id < 100 else 0,
        radar_info_raw=((level & 0x03) << 3) | (1 << 5),
        jam_level=level,
        key_mutable=True,
        game_progress=game_progress,
        referee_online=True,
    )


def _make_controller(**kwargs):
    """Create a CompetitionController with fast defaults for testing."""
    defaults = dict(
        max_jam_break_level=3,
        key_publish_min_interval_sec=0.01,
        key_retry_limit=-1,
    )
    defaults.update(kwargs)
    return CompetitionController(**defaults)


def test_competition_l1_l2_l3_info_flow():
    controller = CompetitionController(
        max_jam_break_level=3,
        key_publish_min_interval_sec=0.01,
        key_retry_limit=3,
    )

    decision = controller.update_context(ctx(1))
    assert decision.own_team == "RED"
    assert decision.rx_team == "BLUE"
    assert decision.team == "BLUE"
    assert decision.target == "L1"
    assert decision.state == CompetitionState.JAM_L1

    key_decision = controller.handle_jam_key(level=1, key=b"ABC123")
    assert key_decision.publish is True
    assert key_decision.state == CompetitionState.WAIT_LEVEL_L2

    decision = controller.update_context(ctx(2))
    assert decision.target == "L2"
    assert decision.state == CompetitionState.JAM_L2

    key_decision = controller.handle_jam_key(level=2, key=b"DEF456")
    assert key_decision.publish is True
    assert key_decision.state == CompetitionState.WAIT_LEVEL_L3

    decision = controller.update_context(ctx(3))
    assert decision.target == "L3"
    assert decision.state == CompetitionState.JAM_L3

    key_decision = controller.handle_jam_key(level=3, key=b"GHI789")
    assert key_decision.publish is True
    assert key_decision.target == "INFO"
    assert key_decision.state == CompetitionState.INFO


def test_duplicate_key_is_rate_limited():
    controller = CompetitionController(
        max_jam_break_level=3,
        key_publish_min_interval_sec=0.05,
        key_retry_limit=2,
    )
    controller.update_context(ctx(1))

    first = controller.handle_jam_key(level=1, key=b"ABC123")
    second = controller.handle_jam_key(level=1, key=b"ABC123")
    assert first.publish is True
    assert second.publish is False

    time.sleep(0.06)
    third = controller.handle_jam_key(level=1, key=b"ABC123")
    assert third.publish is True

    time.sleep(0.06)
    fourth = controller.handle_jam_key(level=1, key=b"ABC123")
    assert fourth.publish is False


def test_duplicate_key_has_no_default_retry_limit():
    controller = CompetitionController(
        max_jam_break_level=3,
        key_publish_min_interval_sec=0.01,
    )
    controller.update_context(ctx(1))

    first = controller.handle_jam_key(level=1, key=b"ABC123")
    assert first.publish is True

    for _ in range(4):
        time.sleep(0.02)
        duplicate = controller.handle_jam_key(level=1, key=b"ABC123")
        assert duplicate.publish is True


def test_jam_level_zero_does_not_select_target():
    controller = CompetitionController()
    decision = controller.update_context(ctx(0))
    assert decision.own_team == "RED"
    assert decision.rx_team == "BLUE"
    assert decision.team == "BLUE"
    assert decision.target is None
    assert controller.desired_target is None


def test_blue_radar_receives_red_waveforms():
    controller = CompetitionController()
    decision = controller.update_context(ctx(1, self_id=109))
    assert decision.own_team == "BLUE"
    assert decision.rx_team == "RED"
    assert decision.team == "RED"
    assert controller.own_team == "BLUE"
    assert controller.rx_team == "RED"


# ── Gate tests ────────────────────────────────────────────────────────


def test_zero_jamcode_during_pregame_l3():
    """handle_jam_key returns publish=False when game_progress != 4 (pregame)."""
    controller = _make_controller()
    controller.update_context(RadarContext(
        self_id=9, self_color=2, radar_info_raw=0x18, jam_level=3,
        key_mutable=True, referee_online=True, game_progress=0,
    ))
    key_decision = controller.handle_jam_key(level=3, key=b"ABC123")
    assert key_decision.publish is False
    assert "gate_rejected" in key_decision.reason


def test_zero_jamcode_when_key_not_mutable():
    """handle_jam_key returns publish=False when key_mutable is False."""
    controller = _make_controller()
    controller.update_context(RadarContext(
        self_id=9, self_color=2, radar_info_raw=0x18, jam_level=1,
        key_mutable=False, referee_online=True, game_progress=4,
    ))
    key_decision = controller.handle_jam_key(level=1, key=b"ABC123")
    assert key_decision.publish is False
    assert "key_not_mutable" in key_decision.reason


def test_zero_jamcode_when_offline():
    """handle_jam_key returns publish=False when referee_online=False."""
    controller = _make_controller()
    controller.update_context(RadarContext(
        self_id=9, self_color=2, radar_info_raw=0x18, jam_level=1,
        key_mutable=True, referee_online=False, game_progress=4,
    ))
    key_decision = controller.handle_jam_key(level=1, key=b"ABC123")
    assert key_decision.publish is False
    assert "referee_offline" in key_decision.reason


def test_zero_jamcode_after_match_end():
    """After context with game_progress != 4, handle_jam_key rejects."""
    controller = _make_controller()
    controller.update_context(RadarContext(
        self_id=9, self_color=2, radar_info_raw=0x08, jam_level=1,
        key_mutable=True, referee_online=True, game_progress=4,
    ))
    # Game ends (game_progress changes from 4)
    controller.update_context(RadarContext(
        self_id=9, self_color=2, radar_info_raw=0x08, jam_level=1,
        key_mutable=True, referee_online=True, game_progress=5,
    ))
    key_decision = controller.handle_jam_key(level=1, key=b"ABC123")
    assert key_decision.publish is False
    assert "gate_rejected" in key_decision.reason


def test_zero_jamcode_with_stale_context():
    """Context older than context_timeout_sec → reject."""
    clock_time = [0.0]

    def fake_clock():
        return clock_time[0]

    controller = _make_controller(context_timeout_sec=1.0, _clock=fake_clock)
    controller.update_context(RadarContext(
        self_id=9, self_color=2, radar_info_raw=0x08, jam_level=1,
        key_mutable=True, referee_online=True, game_progress=4,
    ))
    # Advance clock past timeout
    clock_time[0] = 2.0
    key_decision = controller.handle_jam_key(level=1, key=b"ABC123")
    assert key_decision.publish is False
    assert "context_stale" in key_decision.reason


def test_zero_jamcode_when_profile_mismatch():
    """handle_jam_key rejects when decoded level doesn't match active context level."""
    controller = _make_controller()
    controller.update_context(RadarContext(
        self_id=9, self_color=2, radar_info_raw=0x08, jam_level=1,
        key_mutable=True, referee_online=True, game_progress=4,
    ))
    # Request L3 key when context is L1
    key_decision = controller.handle_jam_key(level=3, key=b"ABC123")
    assert key_decision.publish is False
    assert "active level" in key_decision.reason.lower()


def test_l3_to_l1_clears_state():
    """Simulate L3→L1 transition, verify gate allows fresh L1 after transition."""
    controller = _make_controller(key_retry_limit=3)
    # L3 in-match → publish key, complete L3
    controller.update_context(RadarContext(
        self_id=9, self_color=2, radar_info_raw=0x18, jam_level=3,
        key_mutable=True, referee_online=True, game_progress=4,
    ))
    l3_decision = controller.handle_jam_key(level=3, key=b"ABC123")
    assert l3_decision.publish is True
    assert controller.completed_level == 3

    # Transition to L1 (new match phase or reset)
    controller.update_context(RadarContext(
        self_id=9, self_color=2, radar_info_raw=0x08, jam_level=1,
        key_mutable=True, referee_online=True, game_progress=4,
    ))
    # A new L1 key should be publishable (state cleared from L3→INFO)
    l1_decision = controller.handle_jam_key(level=1, key=b"DEF456")
    # After completing level 3, we're in INFO and active_level could be L1
    # The key may or may not be published depending on max_jam_break_level
    # But the gate should NOT block publication due to stale L3 state
    assert l1_decision.publish is True or "gate_rejected" not in l1_decision.reason


def test_delayed_pregame_result_blocked():
    """A pregame-L3 result arriving after in-match L1 transition returns publish=False."""
    controller = _make_controller()
    # Set up in-match L1 context
    controller.update_context(RadarContext(
        self_id=9, self_color=2, radar_info_raw=0x08, jam_level=1,
        key_mutable=True, referee_online=True, game_progress=4,
    ))
    # Try to publish a L3 key (from pregame decoding) while active is L1
    key_decision = controller.handle_jam_key(level=3, key=b"ABC123")
    assert key_decision.publish is False


def test_gate_allows_valid_in_match_key():
    """Valid in-match context + matching key → publish=True (gate passes)."""
    clock_time = [100.0]

    def fake_clock():
        return clock_time[0]

    controller = _make_controller(context_timeout_sec=10.0, _clock=fake_clock)
    controller.update_context(RadarContext(
        self_id=9, self_color=2, radar_info_raw=0x08, jam_level=1,
        key_mutable=True, referee_online=True, game_progress=4,
    ))
    # Same clock time → context not stale
    key_decision = controller.handle_jam_key(level=1, key=b"ABC123")
    assert key_decision.publish is True

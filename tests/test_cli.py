from rf_transmitter.cli import build_parser


def test_dry_run_is_the_default_and_arm_is_explicit() -> None:
    args = build_parser().parse_args(["synthetic", "fixtures/synthetic/cross_packet_0a06.json"])
    assert args.dry_run is True
    assert args.arm_token is None


def test_non_dry_run_requires_opt_in_flag() -> None:
    args = build_parser().parse_args(["official", "fixtures/manifests/example_official_iq.json", "--transmit", "--arm-token", "I_CONFIRM_CONTROLLED_RF"])
    assert args.dry_run is False

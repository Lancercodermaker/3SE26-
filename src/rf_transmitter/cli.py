import argparse
from pathlib import Path

from rf_transmitter.device import FakeTxDevice, PlutoTxDevice, TxDevice
from rf_transmitter.evidence import finalize_evidence, finalize_failure_evidence
from rf_transmitter.manifest import load_official_iq_manifest
from rf_transmitter.official_iq import prepare_official_waveform, verify_waveform_source
from rf_transmitter.models import Waveform
from rf_transmitter.runner import TransmitterRunner
from rf_transmitter.safety import TxProfile, validate_request, validate_waveform
from rf_transmitter.synth import load_synthetic_fixture, prepare_synthetic_waveform


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rf-transmitter")
    subcommands = parser.add_subparsers(dest="input_kind", required=True)
    for name in ("official", "synthetic"):
        command = subcommands.add_parser(name)
        command.add_argument("input")
        command.add_argument("--transmit", action="store_false", dest="dry_run", default=True)
        command.add_argument("--arm-token")
        command.add_argument("--uri", default="ip:192.168.2.1")
        command.add_argument("--duration-s", type=float, default=1.0)
        command.add_argument("--evidence-root", type=Path, default=Path("evidence"))
        command.add_argument("--sample-rate-hz", type=int, default=2_500_000)
        command.add_argument("--center-frequency-hz", type=int, default=433_200_000)
        command.add_argument("--gain-db", type=float, default=-60.0)
        command.add_argument("--amplitude", type=float, default=0.1)
        command.add_argument("--bandwidth-hz", type=int, default=940_000)
        command.add_argument("--oracle-result", choices=("not_evaluated", "pass"), default="not_evaluated")
        default_assertion_name = "official_iq_replayed" if name == "official" else "synthetic_vector_generated"
        command.add_argument("--assertion-name", default=default_assertion_name)
    return parser


def main(argv: list[str] | None = None, *, device: TxDevice | None = None) -> int:
    args = build_parser().parse_args(argv)
    profile = TxProfile(
        args.uri,
        args.sample_rate_hz,
        args.center_frequency_hz,
        args.gain_db,
        args.amplitude,
        args.duration_s,
        args.bandwidth_hz,
    )
    waveform: Waveform | None = None
    try:
        if args.input_kind == "official":
            official_input = load_official_iq_manifest(Path(args.input))
            waveform = prepare_official_waveform(official_input, output_rate_hz=args.sample_rate_hz)
        else:
            waveform = prepare_synthetic_waveform(
                load_synthetic_fixture(Path(args.input), bandwidth_hz=args.bandwidth_hz),
                output_rate_hz=args.sample_rate_hz,
            )

        verify_waveform_source(waveform)
        validate_request(profile, dry_run=args.dry_run, arm_token=args.arm_token)
        validate_waveform(waveform, expected_sample_rate_hz=profile.sample_rate_hz)
        if device is None:
            device = FakeTxDevice() if args.dry_run else PlutoTxDevice(
                args.uri,
                sample_rate_hz=args.sample_rate_hz,
                center_frequency_hz=args.center_frequency_hz,
                gain_db=args.gain_db,
                bandwidth_hz=int(args.bandwidth_hz),
            )
        result = TransmitterRunner(device=device, evidence_root=args.evidence_root).run(
            waveform,
            profile,
            dry_run=args.dry_run,
            arm_token=args.arm_token,
            assertion_name=args.assertion_name,
            assertion_passed=args.oracle_result == "pass",
        )
    except BaseException as error:
        if isinstance(waveform, Waveform):
            try:
                result = finalize_evidence(
                    args.evidence_root,
                    waveform=waveform,
                    profile=profile.__dict__,
                    assertion_name=args.assertion_name,
                    passed=False,
                    safe_failure_reason="cli_preflight_error",
                )
            except BaseException:
                result = finalize_failure_evidence(
                    args.evidence_root,
                    waveform=waveform,
                    profile=profile.__dict__,
                    assertion_name=args.assertion_name,
                    safe_failure_reason="cli_preflight_error",
                    verification_error=error,
                )
        else:
            result = finalize_failure_evidence(
                args.evidence_root,
                waveform=None,
                profile=profile.__dict__,
                assertion_name=args.assertion_name,
                safe_failure_reason="cli_preflight_error",
                verification_error=error,
            )
    print(result.assertions_path)
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

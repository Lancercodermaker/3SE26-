import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import rf_transmitter.cli as cli
from rf_transmitter.cli import build_parser
from rf_transmitter.device import FakeTxDevice
from rf_transmitter.synth import load_synthetic_fixture


class FailingTxDevice:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def transmit(self, samples: np.ndarray, *, dry_run: bool, arm_token: str | None) -> None:
        self.calls.append("transmit")
        raise RuntimeError("device failure")

    def stop(self) -> None:
        self.calls.append("stop")


def test_dry_run_is_the_default_and_arm_is_explicit() -> None:
    args = build_parser().parse_args(["synthetic", "fixtures/synthetic/cross_packet_0a06.json"])
    assert args.dry_run is True
    assert args.arm_token is None


def test_non_dry_run_requires_opt_in_flag() -> None:
    args = build_parser().parse_args(["official", "fixtures/manifests/example_official_iq.json", "--transmit", "--arm-token", "I_CONFIRM_CONTROLLED_RF"])
    assert args.dry_run is False


def test_parser_exposes_safe_profile_and_evidence_defaults() -> None:
    args = build_parser().parse_args(["synthetic", "fixtures/synthetic/cross_packet_0a06.json"])

    assert args.uri == "ip:192.168.2.1"
    assert args.evidence_root == Path("evidence")
    assert args.sample_rate_hz == 2_500_000
    assert args.center_frequency_hz == 433_200_000
    assert args.gain_db == -60.0
    assert args.amplitude == 0.1
    assert args.bandwidth_hz == 940_000
    assert args.oracle_result == "not_evaluated"
    assert args.assertion_name == "synthetic_vector_generated"


def test_parser_uses_official_assertion_default_and_allows_override() -> None:
    official = build_parser().parse_args(["official", "manifest.json"])
    overridden = build_parser().parse_args(["official", "manifest.json", "--assertion-name", "official_custom"])

    assert official.assertion_name == "official_iq_replayed"
    assert overridden.assertion_name == "official_custom"


def test_loads_the_checked_in_fixture_bytes_and_records_provenance() -> None:
    path = Path("fixtures/synthetic/cross_packet_0a06.json")
    waveform = load_synthetic_fixture(path, bandwidth_hz=940_000)

    assert waveform.source_kind == "synthetic_vector"
    assert waveform.provenance["source_kind"] == "synthetic_vector"
    assert waveform.provenance["vector_id"] == path.stem
    assert waveform.provenance["input_path"] == str(path.resolve())
    assert waveform.provenance["input_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert waveform.provenance["bandwidth_hz"] == 940_000
    assert waveform.provenance["synthesis_profile"] == "V1.5"
    assert waveform.provenance["synthesis_version"] == "1"
    assert waveform.provenance["sample_rate_hz"] == 1_000_000
    assert waveform.provenance["sps"] == 52
    assert waveform.provenance["bt"] == 0.35
    assert waveform.provenance["samples_sha256"] == waveform.samples_sha256
    assert waveform.samples.size == 2 * 27 * 8 * 52


@pytest.mark.parametrize(
    "contents",
    [
        "not-json",
        json.dumps({"payloads_hex": []}),
        json.dumps({"payloads_hex": ["00"]}),
        json.dumps({"payloads_hex": ["GG" * 15]}),
        json.dumps({"payloads_hex": ["00" * 15], "unknown": True}),
    ],
)
def test_rejects_malformed_synthetic_fixtures(tmp_path: Path, contents: str) -> None:
    fixture = tmp_path / "malformed.json"
    fixture.write_text(contents, encoding="utf-8")

    with pytest.raises((ValueError, json.JSONDecodeError)):
        load_synthetic_fixture(fixture)


def test_main_synthetic_dry_run_creates_hashed_evidence_and_uses_fake_device(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    device = FakeTxDevice()
    evidence_root = tmp_path / "evidence"

    result = cli.main(
        [
            "synthetic",
            "fixtures/synthetic/cross_packet_0a06.json",
            "--oracle-result",
            "pass",
            "--evidence-root",
            str(evidence_root),
        ],
        device=device,
    )

    assert result == 0
    assert device.calls == ["dry_run", "stop"]
    assertions = evidence_root / "run-0001" / "assertions.json"
    payload = json.loads(assertions.read_text(encoding="utf-8"))
    fixture = Path("fixtures/synthetic/cross_packet_0a06.json")
    assert payload["source_kind"] == "synthetic_vector"
    assert payload["input_sha256"] == hashlib.sha256(fixture.read_bytes()).hexdigest()
    source = load_synthetic_fixture(fixture)
    assert payload["provenance"]["samples_sha256"] == source.samples_sha256
    assert payload["samples_sha256"] != source.samples_sha256
    assert payload["profile"]["sample_rate_hz"] == 2_500_000
    assert payload["profile"]["bandwidth_hz"] == 940_000
    assert payload["assertions"] == [{
        "name": "synthetic_vector_generated",
        "passed": True,
        "source_kind": "synthetic_vector",
        "input_sha256": payload["input_sha256"],
        "samples_sha256": payload["samples_sha256"],
    }]
    assert str(assertions) in capsys.readouterr().out


def test_main_defaults_to_not_evaluated_and_persists_failure(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    result = cli.main([
        "synthetic",
        "fixtures/synthetic/cross_packet_0a06.json",
        "--evidence-root",
        str(tmp_path / "evidence"),
    ])

    assertions = tmp_path / "evidence" / "run-0001" / "assertions.json"
    assert result == 1
    assert str(assertions) in capsys.readouterr().out
    payload = json.loads(assertions.read_text(encoding="utf-8"))
    assert payload["safe_failure_reason"] == "oracle_not_evaluated"
    assert payload["assertions"][0]["passed"] is False


def test_main_loader_failure_persists_failure_evidence(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    result = cli.main([
        "synthetic",
        str(tmp_path / "missing.json"),
        "--evidence-root",
        str(tmp_path / "evidence"),
    ])

    assertions = tmp_path / "evidence" / "run-0001" / "assertions.json"
    assert result == 1
    assert assertions.exists()
    assert str(assertions) in capsys.readouterr().out
    payload = json.loads(assertions.read_text(encoding="utf-8"))
    assert payload["safe_failure_reason"] == "cli_preflight_error"
    assert payload["source_verification"] == "unverified"


def test_main_pluto_constructor_failure_persists_failure_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def failing_pluto(*_: object, **__: object) -> object:
        raise RuntimeError("hardware init failed")

    monkeypatch.setattr(cli, "PlutoTxDevice", failing_pluto)
    result = cli.main([
        "synthetic",
        "fixtures/synthetic/cross_packet_0a06.json",
        "--transmit",
        "--arm-token",
        "I_CONFIRM_CONTROLLED_RF",
        "--oracle-result",
        "pass",
        "--evidence-root",
        str(tmp_path / "evidence"),
    ])

    payload = json.loads((tmp_path / "evidence" / "run-0001" / "assertions.json").read_text(encoding="utf-8"))
    assert result == 1
    assert payload["safe_failure_reason"] == "cli_preflight_error"
    assert payload["assertions"][0]["passed"] is False


def test_main_returns_one_and_prints_finalized_failure_evidence(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    device = FailingTxDevice()
    evidence_root = tmp_path / "evidence"

    result = cli.main(
        [
            "synthetic",
            "fixtures/synthetic/cross_packet_0a06.json",
            "--evidence-root",
            str(evidence_root),
        ],
        device=device,
    )

    assertions = evidence_root / "run-0001" / "assertions.json"
    assert result == 1
    assert device.calls == ["transmit", "stop"]
    assert str(assertions) in capsys.readouterr().out
    payload = json.loads(assertions.read_text(encoding="utf-8"))
    assert payload["assertions"][0]["passed"] is False
    assert payload["safe_failure_reason"] == "device_transmit_error"


def test_main_official_dry_run_uses_hash_verified_manifest_without_hardware(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    recording = tmp_path / "capture.c64"
    samples = np.array([1 + 0j, -1 + 0j, 0.25 + 0.5j, -0.25 - 0.5j], dtype=np.complex64)
    recording.write_bytes(samples.tobytes())
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "id": "temporary-official",
        "source_kind": "official_iq",
        "path": recording.name,
        "sha256": hashlib.sha256(recording.read_bytes()).hexdigest(),
        "sample_rate_hz": 1_000_000,
        "center_frequency_hz": 433_200_000,
        "classification": "candidate",
        "expected": {},
    }), encoding="utf-8")
    device = FakeTxDevice()

    def no_hardware(**_: object) -> object:
        raise AssertionError("PlutoTxDevice must not be created for dry-run")

    monkeypatch.setattr(cli, "PlutoTxDevice", no_hardware)
    result = cli.main(["official", str(manifest), "--oracle-result", "pass", "--evidence-root", str(tmp_path / "evidence")], device=device)

    assert result == 0
    assert device.calls == ["dry_run", "stop"]
    payload = json.loads((tmp_path / "evidence" / "run-0001" / "assertions.json").read_text(encoding="utf-8"))
    assert payload["source_kind"] == "official_iq"
    assert payload["input_sha256"] == hashlib.sha256(recording.read_bytes()).hexdigest()
    assert payload["assertions"][0]["name"] == "official_iq_replayed"


def test_main_transmit_rejects_missing_arm_before_constructing_pluto(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    recording = tmp_path / "capture.c64"
    recording.write_bytes(np.ones(4, dtype=np.complex64).tobytes())
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "id": "temporary-official",
        "source_kind": "official_iq",
        "path": recording.name,
        "sha256": hashlib.sha256(recording.read_bytes()).hexdigest(),
        "sample_rate_hz": 1_000_000,
        "center_frequency_hz": 433_200_000,
        "classification": "candidate",
        "expected": {},
    }), encoding="utf-8")

    def no_hardware(*_: object, **__: object) -> object:
        raise AssertionError("PlutoTxDevice must not be constructed before arm validation")

    monkeypatch.setattr(cli, "PlutoTxDevice", no_hardware)
    result = cli.main(["official", str(manifest), "--transmit", "--evidence-root", str(tmp_path / "evidence")])
    payload = json.loads((tmp_path / "evidence" / "run-0001" / "assertions.json").read_text(encoding="utf-8"))
    assert result == 1
    assert payload["safe_failure_reason"] == "cli_preflight_error"


def test_main_rejects_non_fixed_synthetic_sample_rate_before_constructing_pluto(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_hardware(*_: object, **__: object) -> object:
        raise AssertionError("PlutoTxDevice must not be constructed for invalid synthetic rate")

    monkeypatch.setattr(cli, "PlutoTxDevice", no_hardware)
    result = cli.main([
        "synthetic",
        "fixtures/synthetic/cross_packet_0a06.json",
        "--transmit",
        "--arm-token",
        "I_CONFIRM_CONTROLLED_RF",
        "--sample-rate-hz",
        "2_000_000",
        "--evidence-root",
        str(tmp_path / "evidence"),
    ])
    payload = json.loads((tmp_path / "evidence" / "run-0001" / "assertions.json").read_text(encoding="utf-8"))
    assert result == 1
    assert payload["safe_failure_reason"] == "cli_preflight_error"


def test_main_synthetic_dry_run_selects_fake_device_without_injection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_hardware(**_: object) -> object:
        raise AssertionError("PlutoTxDevice must not be created for dry-run")

    monkeypatch.setattr(cli, "PlutoTxDevice", no_hardware)
    result = cli.main([
        "synthetic",
        "fixtures/synthetic/cross_packet_0a06.json",
        "--oracle-result",
        "pass",
        "--evidence-root",
        str(tmp_path / "evidence"),
    ])

    assert result == 0
    assertions = tmp_path / "evidence" / "run-0001" / "assertions.json"
    assert assertions.exists()
    assert json.loads(assertions.read_text(encoding="utf-8"))["assertions"][0]["passed"] is True


def test_console_script_metadata_points_to_cli_main() -> None:
    pyproject = Path("pyproject.toml").read_text(encoding="utf-8")
    assert "[project.scripts]" in pyproject
    assert 'rf-transmitter = "rf_transmitter.cli:main"' in pyproject


def test_python_module_entrypoint_executes_dry_run(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(Path("src").resolve())
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "rf_transmitter.cli",
            "synthetic",
            "fixtures/synthetic/cross_packet_0a06.json",
            "--oracle-result",
            "pass",
            "--evidence-root",
            str(evidence_root),
        ],
        capture_output=True,
        text=True,
        check=False,
        env=environment,
    )

    assert completed.returncode == 0, completed.stderr
    assert (evidence_root / "run-0001" / "assertions.json").exists()
    assert str(evidence_root / "run-0001" / "assertions.json") in completed.stdout

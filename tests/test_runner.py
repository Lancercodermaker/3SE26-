import json
import hashlib
from pathlib import Path

import numpy as np
import pytest

import rf_transmitter.runner as runner_module
from rf_transmitter.device import FakeTxDevice
from rf_transmitter.models import Waveform
from rf_transmitter.manifest import load_official_iq_manifest
from rf_transmitter.runner import TransmitterRunner
from rf_transmitter.safety import ARM_TOKEN, TxProfile
from rf_transmitter.synth import load_synthetic_fixture


class RecordingTxDevice:
    def __init__(self) -> None:
        self.samples: np.ndarray | None = None
        self.dry_run: bool | None = None
        self.arm_token: str | None = None
        self.stopped = False

    def transmit(self, samples: np.ndarray, *, dry_run: bool, arm_token: str | None) -> None:
        self.samples = samples
        self.dry_run = dry_run
        self.arm_token = arm_token

    def stop(self) -> None:
        self.stopped = True


class FailingTxDevice:
    def __init__(self, *, transmit_error: bool = False, stop_error: bool = False) -> None:
        self.transmit_error = transmit_error
        self.stop_error = stop_error
        self.calls: list[str] = []

    def transmit(self, samples: np.ndarray, *, dry_run: bool, arm_token: str | None) -> None:
        self.calls.append("transmit")
        if self.transmit_error:
            raise RuntimeError("transmit should not escape")

    def stop(self) -> None:
        self.calls.append("stop")
        if self.stop_error:
            raise RuntimeError("stop should not escape")


class BaseExceptionTxDevice:
    def __init__(self, *, transmit_error: BaseException, stop_error: BaseException | None = None) -> None:
        self.transmit_error = transmit_error
        self.stop_error = stop_error
        self.calls: list[str] = []

    def transmit(self, samples: np.ndarray, *, dry_run: bool, arm_token: str | None) -> None:
        self.calls.append("transmit")
        raise self.transmit_error

    def stop(self) -> None:
        self.calls.append("stop")
        if self.stop_error is not None:
            raise self.stop_error


class EventTxDevice:
    def __init__(self, events: list[str]) -> None:
        self.events = events

    def transmit(self, samples: np.ndarray, *, dry_run: bool, arm_token: str | None) -> None:
        self.events.append("transmit")

    def stop(self) -> None:
        self.events.append("stop")


class MutatingStopDevice:
    def __init__(self, recording: Path, replacement: bytes) -> None:
        self.recording = recording
        self.replacement = replacement
        self.calls: list[str] = []

    def transmit(self, samples: np.ndarray, *, dry_run: bool, arm_token: str | None) -> None:
        self.calls.append("transmit")

    def stop(self) -> None:
        self.calls.append("stop")
        self.recording.write_bytes(self.replacement)


def _synthetic_waveform() -> Waveform:
    return load_synthetic_fixture(Path("fixtures/synthetic/cross_packet_0a06.json"))


def _assert_verified_provenance(payload: dict[str, object], waveform: Waveform) -> None:
    assert payload["source_kind"] == waveform.source_kind
    assert payload["input_sha256"] == waveform.provenance["input_sha256"]
    assert payload["samples_sha256"] == waveform.samples_sha256


def test_runner_stops_device_before_finalizing_evidence(tmp_path: Path) -> None:
    device = FakeTxDevice()
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)
    waveform = _synthetic_waveform()
    result = runner.run(waveform, TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="synthetic_vector_generated", assertion_passed=True)
    assert device.calls == ["dry_run", "stop"]
    assert json.loads(result.assertions_path.read_text())["source_kind"] == "synthetic_vector"


def test_runner_persists_failure_evidence_when_transmit_raises(tmp_path: Path) -> None:
    device = FailingTxDevice(transmit_error=True)
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)
    waveform = _synthetic_waveform()

    result = runner.run(waveform, TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="transmit", assertion_passed=True)

    assert device.calls == ["transmit", "stop"]
    assert result.passed is False
    payload = json.loads(result.assertions_path.read_text(encoding="utf-8"))
    assert payload["safe_failure_reason"] == "device_transmit_error"
    assert payload["assertions"][0]["passed"] is False
    _assert_verified_provenance(payload, waveform)


def test_runner_persists_failure_evidence_when_stop_raises(tmp_path: Path) -> None:
    device = FailingTxDevice(stop_error=True)
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)
    waveform = _synthetic_waveform()

    result = runner.run(waveform, TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="stop", assertion_passed=True)

    assert device.calls == ["transmit", "stop"]
    assert result.passed is False
    payload = json.loads(result.assertions_path.read_text(encoding="utf-8"))
    assert payload["safe_failure_reason"] == "device_stop_error"
    _assert_verified_provenance(payload, waveform)


def test_runner_uses_stop_failure_reason_when_transmit_and_stop_raise(tmp_path: Path) -> None:
    device = FailingTxDevice(transmit_error=True, stop_error=True)
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)

    result = runner.run(_synthetic_waveform(), TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="both", assertion_passed=True)

    assert device.calls == ["transmit", "stop"]
    assert result.passed is False
    assert json.loads(result.assertions_path.read_text(encoding="utf-8"))["safe_failure_reason"] == "device_stop_error"


@pytest.mark.parametrize(
    "transmit_error",
    [KeyboardInterrupt("interrupt"), SystemExit("exit")],
    ids=["keyboard-interrupt", "system-exit"],
)
def test_runner_finalizes_evidence_when_transmit_raises_base_exception(tmp_path: Path, transmit_error: BaseException) -> None:
    device = BaseExceptionTxDevice(transmit_error=transmit_error)
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)

    try:
        result = runner.run(_synthetic_waveform(), TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="base_exception", assertion_passed=True)
    except BaseException as error:
        pytest.fail(f"runner leaked {type(error).__name__}")

    assert device.calls == ["transmit", "stop"]
    assert result.passed is False
    payload = json.loads(result.assertions_path.read_text(encoding="utf-8"))
    assert payload["assertions"][0]["passed"] is False
    assert payload["safe_failure_reason"] == "device_transmit_error"


def test_runner_prefers_stop_failure_reason_when_base_exception_and_stop_raise(tmp_path: Path) -> None:
    device = BaseExceptionTxDevice(transmit_error=KeyboardInterrupt("interrupt"), stop_error=SystemExit("stop exit"))
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)

    try:
        result = runner.run(_synthetic_waveform(), TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="base_and_stop", assertion_passed=True)
    except BaseException as error:
        pytest.fail(f"runner leaked {type(error).__name__}")

    assert device.calls == ["transmit", "stop"]
    assert result.passed is False
    assert json.loads(result.assertions_path.read_text(encoding="utf-8"))["safe_failure_reason"] == "device_stop_error"


def test_runner_stops_before_finalizing_success_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []
    original_finalize = runner_module.finalize_evidence

    def record_finalize(*args: object, **kwargs: object):
        events.append("evidence")
        return original_finalize(*args, **kwargs)

    monkeypatch.setattr(runner_module, "finalize_evidence", record_finalize)
    result = TransmitterRunner(device=EventTxDevice(events), evidence_root=tmp_path).run(
        _synthetic_waveform(),
        TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0),
        dry_run=True,
        arm_token=None,
        assertion_name="success",
        assertion_passed=True,
    )

    assert events == ["transmit", "stop", "evidence"]
    assert result.passed is True


def test_runner_requires_explicit_assertion_result_for_pass(tmp_path: Path) -> None:
    result = TransmitterRunner(device=FakeTxDevice(), evidence_root=tmp_path).run(
        _synthetic_waveform(),
        TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0),
        dry_run=True,
        arm_token=None,
        assertion_name="oracle_result",
        assertion_passed=False,
    )

    payload = json.loads(result.assertions_path.read_text(encoding="utf-8"))
    assert result.passed is False
    assert payload["source_kind"] == "synthetic_vector"
    assert payload["assertions"][0]["passed"] is False
    assert payload["safe_failure_reason"] == "oracle_not_evaluated"


def test_runner_passes_arm_token_to_device(tmp_path: Path) -> None:
    device = RecordingTxDevice()
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)
    waveform = _synthetic_waveform()

    runner.run(
        waveform,
        TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0),
        dry_run=False,
        arm_token=ARM_TOKEN,
        assertion_name="synthetic_vector_generated",
        assertion_passed=True,
    )

    assert device.arm_token == ARM_TOKEN
    assert device.stopped is True


def test_runner_repeats_waveform_to_fill_requested_duration(tmp_path: Path) -> None:
    device = RecordingTxDevice()
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)
    waveform = _synthetic_waveform()

    runner.run(
        waveform,
        TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 0.1),
        dry_run=True,
        arm_token=None,
        assertion_name="synthetic_vector_generated",
        assertion_passed=True,
    )

    assert device.samples is not None
    assert len(device.samples) == 100_000
    np.testing.assert_array_equal(device.samples, np.resize(waveform.samples, 100_000))


def test_runner_rejects_sample_rate_mismatch_before_transmit(tmp_path: Path) -> None:
    device = RecordingTxDevice()
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)
    waveform = _synthetic_waveform()

    result = runner.run(
        waveform,
        TxProfile("fake", 2_000_000, 433_200_000, -60.0, 1.0, 1.0),
        dry_run=True,
        arm_token=None,
        assertion_name="synthetic_vector_generated",
        assertion_passed=True,
    )

    assert device.samples is None
    assert result.passed is False
    payload = json.loads(result.assertions_path.read_text())
    assert payload["safe_failure_reason"] == "input_validation_error"
    _assert_verified_provenance(payload, waveform)


def test_runner_refuses_to_relabel_synthetic_as_official(tmp_path: Path) -> None:
    runner = TransmitterRunner(device=FakeTxDevice(), evidence_root=tmp_path)
    waveform = _synthetic_waveform()
    result = runner.run(waveform, TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="synthetic_vector_generated", assertion_passed=True)
    assert "official" not in result.assertions_path.read_text()


def test_runner_rejects_mutated_samples_before_transmit(tmp_path: Path) -> None:
    device = RecordingTxDevice()
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)
    waveform = _synthetic_waveform()
    waveform.samples.flags.writeable = True
    waveform.samples[0] = 0.5 + 0j

    result = runner.run(waveform, TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="synthetic_vector_generated", assertion_passed=True)

    assert device.samples is None
    assert result.passed is False
    assert json.loads(result.assertions_path.read_text())["safe_failure_reason"] == "input_validation_error"


def test_runner_rejects_forged_official_samples_before_transmit(tmp_path: Path) -> None:
    recording = tmp_path / "official.c64"
    source = np.arange(8, dtype=np.float32).astype(np.complex64)
    source.tofile(recording)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"id": "oracle-1", "source_kind": "official_iq", "path": recording.name, "sha256": hashlib.sha256(recording.read_bytes()).hexdigest(), "sample_rate_hz": 1_000_000, "center_frequency_hz": 433_200_000, "classification": "candidate", "expected": {}}), encoding="utf-8")
    official_input = load_official_iq_manifest(manifest)
    waveform = Waveform(
        np.full(8, 0.5 + 0j, dtype=np.complex64),
        1_000_000,
        "official_iq",
        {"source_kind": "official_iq", "manifest_id": official_input.id, "input_sha256": official_input.sha256, "input_path": str(recording.resolve()), "resample": "none", "resample_algorithm": "none", "resample_version": "1", "output_sample_count": 8},
        official_input,
    )
    device = RecordingTxDevice()
    runner = TransmitterRunner(device=device, evidence_root=tmp_path / "evidence")

    result = runner.run(waveform, TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="official_verified", assertion_passed=True)

    assert device.samples is None
    assert result.passed is False
    assert json.loads(result.assertions_path.read_text())["safe_failure_reason"] == "input_validation_error"


def test_runner_persists_unverified_failure_when_source_changes_during_run(tmp_path: Path) -> None:
    recording = tmp_path / "official.c64"
    source = (np.arange(8, dtype=np.float32) * 0.1).astype(np.complex64)
    source.tofile(recording)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"id": "oracle-1", "source_kind": "official_iq", "path": recording.name, "sha256": hashlib.sha256(recording.read_bytes()).hexdigest(), "sample_rate_hz": 1_000_000, "center_frequency_hz": 433_200_000, "classification": "candidate", "expected": {}}), encoding="utf-8")
    official_input = load_official_iq_manifest(manifest)
    from rf_transmitter.official_iq import prepare_official_waveform

    waveform = prepare_official_waveform(official_input, output_rate_hz=1_000_000)
    device = MutatingStopDevice(recording, b"changed")
    result = TransmitterRunner(device=device, evidence_root=tmp_path / "evidence").run(
        waveform,
        TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0),
        dry_run=True,
        arm_token=None,
        assertion_name="official_verified",
        assertion_passed=True,
    )

    assert device.calls == ["transmit", "stop"]
    assert result.passed is False
    payload = json.loads(result.assertions_path.read_text(encoding="utf-8"))
    assert payload["safe_failure_reason"] == "evidence_verification_error"
    assert payload["source_verification"] == "unverified"
    assert payload["input_sha256"] is None
    assert payload["assertions"][0]["passed"] is False

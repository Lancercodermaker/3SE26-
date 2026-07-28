import json
from pathlib import Path

import numpy as np
import pytest

from rf_transmitter.device import FakeTxDevice
from rf_transmitter.models import Waveform
from rf_transmitter.runner import TransmitterRunner
from rf_transmitter.safety import ARM_TOKEN, TxProfile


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


def test_runner_stops_device_before_finalizing_evidence(tmp_path: Path) -> None:
    device = FakeTxDevice()
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)
    waveform = Waveform(np.ones(8, dtype=np.complex64), 1_000_000, "synthetic_vector", {"vector_id": "cross-packet"})
    result = runner.run(waveform, TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="synthetic_vector_generated")
    assert device.calls == ["dry_run", "stop"]
    assert json.loads(result.assertions_path.read_text())["source_kind"] == "synthetic_vector"


def test_runner_passes_arm_token_to_device(tmp_path: Path) -> None:
    device = RecordingTxDevice()
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)
    waveform = Waveform(np.ones(8, dtype=np.complex64), 1_000_000, "synthetic_vector", {})

    runner.run(
        waveform,
        TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0),
        dry_run=False,
        arm_token=ARM_TOKEN,
        assertion_name="synthetic_vector_generated",
    )

    assert device.arm_token == ARM_TOKEN
    assert device.stopped is True


def test_runner_bounds_transmitted_samples_by_duration(tmp_path: Path) -> None:
    device = RecordingTxDevice()
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)
    waveform = Waveform(np.ones(200_000, dtype=np.complex64), 1_000_000, "synthetic_vector", {})

    runner.run(
        waveform,
        TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 0.1),
        dry_run=True,
        arm_token=None,
        assertion_name="synthetic_vector_generated",
    )

    assert device.samples is not None
    assert len(device.samples) == 100_000


def test_runner_rejects_sample_rate_mismatch_before_transmit(tmp_path: Path) -> None:
    device = RecordingTxDevice()
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)
    waveform = Waveform(np.ones(8, dtype=np.complex64), 2_000_000, "synthetic_vector", {})

    with pytest.raises(ValueError, match="sample rate"):
        runner.run(
            waveform,
            TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0),
            dry_run=True,
            arm_token=None,
            assertion_name="synthetic_vector_generated",
        )

    assert device.samples is None


def test_runner_refuses_to_relabel_synthetic_as_official(tmp_path: Path) -> None:
    runner = TransmitterRunner(device=FakeTxDevice(), evidence_root=tmp_path)
    waveform = Waveform(np.ones(8, dtype=np.complex64), 1_000_000, "synthetic_vector", {})
    result = runner.run(waveform, TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="synthetic_vector_generated")
    assert "official" not in result.assertions_path.read_text()

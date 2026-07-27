import json
from pathlib import Path

import numpy as np

from rf_transmitter.device import FakeTxDevice
from rf_transmitter.models import Waveform
from rf_transmitter.runner import TransmitterRunner
from rf_transmitter.safety import TxProfile


def test_runner_stops_device_before_finalizing_evidence(tmp_path: Path) -> None:
    device = FakeTxDevice()
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)
    waveform = Waveform(np.ones(8, dtype=np.complex64), 1_000_000, "synthetic_vector", {"vector_id": "cross-packet"})
    result = runner.run(waveform, TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="synthetic_vector_generated")
    assert device.calls == ["dry_run", "stop"]
    assert json.loads(result.assertions_path.read_text())["source_kind"] == "synthetic_vector"


def test_runner_refuses_to_relabel_synthetic_as_official(tmp_path: Path) -> None:
    runner = TransmitterRunner(device=FakeTxDevice(), evidence_root=tmp_path)
    waveform = Waveform(np.ones(8, dtype=np.complex64), 1_000_000, "synthetic_vector", {})
    result = runner.run(waveform, TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="synthetic_vector_generated")
    assert "official" not in result.assertions_path.read_text()

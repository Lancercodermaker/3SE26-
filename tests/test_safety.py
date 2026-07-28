import hashlib

import numpy as np
import pytest

from rf_transmitter.device import FakeTxDevice, PlutoTxDevice
from rf_transmitter.safety import ARM_TOKEN, SafetyError, TxProfile, validate_request, validate_waveform
from rf_transmitter.models import Waveform


def test_real_transmit_requires_exact_arm_token() -> None:
    profile = TxProfile("ip:192.168.2.1", 1_000_000, 433_200_000, -60.0, 1.0, 2.0)
    with pytest.raises(SafetyError, match="arm token"):
        validate_request(profile, dry_run=False, arm_token=ARM_TOKEN + "_WRONG")


def test_direct_pluto_transmit_requires_exact_arm_token_before_backend_call() -> None:
    class Backend:
        def __init__(self) -> None:
            self.transmissions: list[np.ndarray] = []

        def tx(self, samples: np.ndarray) -> None:
            self.transmissions.append(samples)

    backend = Backend()
    device = object.__new__(PlutoTxDevice)
    device._device = backend

    with pytest.raises(SafetyError, match="arm token"):
        device.transmit(np.ones(4, dtype=np.complex64), dry_run=False, arm_token="wrong")

    assert backend.transmissions == []


def test_dry_run_never_calls_hardware() -> None:
    device = FakeTxDevice()
    device.transmit(np.ones(4, dtype=np.complex64), dry_run=True, arm_token=None)
    assert device.calls == ["dry_run"]


def test_profile_rejects_unbounded_or_out_of_band_request() -> None:
    with pytest.raises(SafetyError, match="duration"):
        validate_request(TxProfile("x", 1_000_000, 433_200_000, -60.0, 0.0, 0.0), dry_run=True, arm_token=None)


def test_profile_rejects_gain_outside_controlled_pluto_range() -> None:
    with pytest.raises(SafetyError, match="gain"):
        validate_request(TxProfile("x", 1_000_000, 433_200_000, 1.0, 1.0, 1.0), dry_run=True, arm_token=None)


@pytest.mark.parametrize("bandwidth_hz", [0, 56_000_001])
def test_profile_rejects_bandwidth_outside_controlled_range(bandwidth_hz: int) -> None:
    with pytest.raises(SafetyError, match="bandwidth"):
        validate_request(TxProfile("x", 1_000_000, 433_200_000, -60.0, 1.0, 1.0, bandwidth_hz), dry_run=True, arm_token=None)


@pytest.mark.parametrize(
    ("samples", "message"),
    [
        (np.array([], dtype=np.complex64), "empty"),
        (np.array([np.nan + 0j], dtype=np.complex64), "finite"),
        (np.array([1.01 + 0j], dtype=np.complex64), "peak"),
    ],
)
def test_waveform_rejects_invalid_iq_samples(samples: np.ndarray, message: str) -> None:
    waveform = Waveform(samples, 1_000_000, "synthetic_vector", {"source_kind": "synthetic_vector", "vector_id": "safety-test", "input_sha256": hashlib.sha256(b"safety-test").hexdigest()})
    with pytest.raises(SafetyError, match=message):
        validate_waveform(waveform, expected_sample_rate_hz=1_000_000)


def test_waveform_rejects_sample_rate_mismatch() -> None:
    waveform = Waveform(np.ones(4, dtype=np.complex64), 2_000_000, "synthetic_vector", {"source_kind": "synthetic_vector", "vector_id": "safety-test", "input_sha256": hashlib.sha256(b"safety-test").hexdigest()})
    with pytest.raises(SafetyError, match="sample rate"):
        validate_waveform(waveform, expected_sample_rate_hz=1_000_000)

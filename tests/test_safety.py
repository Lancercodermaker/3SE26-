import hashlib
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from rf_transmitter.device import FakeTxDevice, PlutoTxDevice
from rf_transmitter.safety import ARM_TOKEN, SafetyError, TxProfile, validate_request, validate_waveform
from rf_transmitter.models import Waveform


def test_real_transmit_requires_exact_arm_token() -> None:
    profile = TxProfile("ip:192.168.3.2", 1_000_000, 433_200_000, -60.0, 1.0, 2.0)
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


def test_direct_pluto_transmit_converts_normalized_iq_and_arms_sync_start() -> None:
    class SyncStart:
        value = "disarm"

    class Backend:
        def __init__(self) -> None:
            self.transmissions: list[np.ndarray] = []
            self._txdac = SimpleNamespace(attrs={"sync_start_enable": SyncStart()})

        def tx(self, samples: np.ndarray) -> None:
            self.transmissions.append(samples)

    backend = Backend()
    device = object.__new__(PlutoTxDevice)
    device._device = backend
    samples = np.array([0.5 + 0.25j, -1.0 + 0j], dtype=np.complex64)

    device.transmit(samples, dry_run=False, arm_token=ARM_TOKEN)

    np.testing.assert_array_equal(
        backend.transmissions[0],
        np.array([8192 + 4096j, -16384 + 0j], dtype=np.complex64),
    )
    assert backend._txdac.attrs["sync_start_enable"].value == "arm"


def test_direct_pluto_transmit_keeps_cyclic_buffer_active_for_waveform_duration() -> None:
    class Backend:
        def __init__(self) -> None:
            self.tx_cyclic_buffer = False
            self.transmissions: list[np.ndarray] = []

        def tx(self, samples: np.ndarray) -> None:
            self.transmissions.append(samples)

    held_for: list[float] = []
    backend = Backend()
    device = object.__new__(PlutoTxDevice)
    device._device = backend
    device._sample_rate_hz = 4
    device._sleep = held_for.append

    device.transmit(np.ones(2, dtype=np.complex64), dry_run=False, arm_token=ARM_TOKEN)

    assert backend.tx_cyclic_buffer is True
    assert held_for == [0.5]


def test_direct_pluto_stop_minimizes_gain_before_destroying_dma_buffer() -> None:
    class Backend:
        def __init__(self) -> None:
            self.calls: list[tuple[str, float | None]] = []

        @property
        def tx_hardwaregain_chan0(self) -> float:
            return -49.75

        @tx_hardwaregain_chan0.setter
        def tx_hardwaregain_chan0(self, value: float) -> None:
            self.calls.append(("gain", value))

        def tx_destroy_buffer(self) -> None:
            self.calls.append(("destroy", None))

    backend = Backend()
    device = object.__new__(PlutoTxDevice)
    device._device = backend

    device.stop()

    assert backend.calls == [("gain", -89.75), ("destroy", None)]


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("sample_rate_hz", 0, "sample rate"),
        ("sample_rate_hz", 1_000_000.5, "sample rate"),
        ("sample_rate_hz", True, "sample rate"),
        ("center_frequency_hz", 399_999_999, "center frequency"),
        ("center_frequency_hz", 500_000_001, "center frequency"),
        ("center_frequency_hz", 433_200_000.0, "center frequency"),
        ("bandwidth_hz", 0, "bandwidth"),
        ("bandwidth_hz", 56_000_001, "bandwidth"),
        ("bandwidth_hz", 940_000.0, "bandwidth"),
        ("gain_db", 1.0, "gain"),
    ],
)
def test_pluto_constructor_rejects_invalid_parameters_before_backend(
    monkeypatch: pytest.MonkeyPatch, field: str, value: object, message: str
) -> None:
    backend_calls: list[str] = []

    class FakePluto:
        def __init__(self, *, uri: str) -> None:
            backend_calls.append(uri)

    monkeypatch.setitem(sys.modules, "adi", SimpleNamespace(Pluto=FakePluto))
    parameters: dict[str, object] = {
        "uri": "ip:192.168.3.2",
        "sample_rate_hz": 1_000_000,
        "center_frequency_hz": 433_200_000,
        "gain_db": -60.0,
        "bandwidth_hz": 940_000,
    }
    parameters[field] = value

    with pytest.raises(SafetyError, match=message):
        PlutoTxDevice(**parameters)

    assert backend_calls == []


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

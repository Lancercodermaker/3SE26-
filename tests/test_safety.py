import numpy as np
import pytest

from rf_transmitter.device import FakeTxDevice
from rf_transmitter.safety import SafetyError, TxProfile, validate_request


def test_real_transmit_requires_exact_arm_token() -> None:
    profile = TxProfile("ip:192.168.2.1", 1_000_000, 433_200_000, -60.0, 1.0, 2.0)
    with pytest.raises(SafetyError, match="arm token"):
        validate_request(profile, dry_run=False, arm_token=None)


def test_dry_run_never_calls_hardware() -> None:
    device = FakeTxDevice()
    device.transmit(np.ones(4, dtype=np.complex64), dry_run=True)
    assert device.calls == ["dry_run"]


def test_profile_rejects_unbounded_or_out_of_band_request() -> None:
    with pytest.raises(SafetyError, match="duration"):
        validate_request(TxProfile("x", 1_000_000, 433_200_000, -60.0, 0.0, 0.0), dry_run=True, arm_token=None)

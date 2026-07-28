from typing import Protocol

import numpy as np

from rf_transmitter.safety import (
    require_arm_token,
    validate_bandwidth,
    validate_center_frequency,
    validate_gain,
    validate_iq_samples,
    validate_sample_rate,
)


class TxDevice(Protocol):
    def transmit(self, samples: np.ndarray, *, dry_run: bool, arm_token: str | None) -> None: ...
    def stop(self) -> None: ...


class FakeTxDevice:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def transmit(self, samples: np.ndarray, *, dry_run: bool, arm_token: str | None) -> None:
        if dry_run:
            self.calls.append("dry_run")
            return
        require_arm_token(arm_token)
        validate_iq_samples(samples)
        self.calls.append("transmit")

    def stop(self) -> None:
        self.calls.append("stop")


class PlutoTxDevice:
    def __init__(self, uri: str, *, sample_rate_hz: int, center_frequency_hz: int, gain_db: float, bandwidth_hz: int) -> None:
        validate_sample_rate(sample_rate_hz)
        validate_center_frequency(center_frequency_hz)
        validate_bandwidth(bandwidth_hz)
        validate_gain(gain_db)
        try:
            import adi
        except ImportError as error:
            raise RuntimeError("install .[hardware] to use Pluto") from error
        self._device = adi.Pluto(uri=uri)
        self._device.sample_rate = sample_rate_hz
        self._device.tx_lo = center_frequency_hz
        self._device.tx_hardwaregain_chan0 = gain_db
        self._device.tx_rf_bandwidth = bandwidth_hz

    def transmit(self, samples: np.ndarray, *, dry_run: bool, arm_token: str | None) -> None:
        if dry_run:
            return
        require_arm_token(arm_token)
        validate_iq_samples(samples)
        self._device.tx(samples)

    def stop(self) -> None:
        self._device.tx_destroy_buffer()

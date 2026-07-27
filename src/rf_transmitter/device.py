from typing import Protocol

import numpy as np


class TxDevice(Protocol):
    def transmit(self, samples: np.ndarray, *, dry_run: bool) -> None: ...
    def stop(self) -> None: ...


class FakeTxDevice:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def transmit(self, samples: np.ndarray, *, dry_run: bool) -> None:
        self.calls.append("dry_run" if dry_run else "transmit")

    def stop(self) -> None:
        self.calls.append("stop")


class PlutoTxDevice:
    def __init__(self, uri: str, *, sample_rate_hz: int, center_frequency_hz: int, gain_db: float, bandwidth_hz: int) -> None:
        try:
            import adi
        except ImportError as error:
            raise RuntimeError("install .[hardware] to use Pluto") from error
        self._device = adi.Pluto(uri=uri)
        self._device.sample_rate = sample_rate_hz
        self._device.tx_lo = center_frequency_hz
        self._device.tx_hardwaregain_chan0 = gain_db
        self._device.tx_rf_bandwidth = bandwidth_hz

    def transmit(self, samples: np.ndarray, *, dry_run: bool) -> None:
        if dry_run:
            return
        self._device.tx(samples)

    def stop(self) -> None:
        self._device.tx_destroy_buffer()

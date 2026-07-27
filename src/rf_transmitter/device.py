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

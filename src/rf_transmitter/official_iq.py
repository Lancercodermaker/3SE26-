from pathlib import Path

import numpy as np

from rf_transmitter.models import Waveform


def load_c64(path: Path) -> np.ndarray:
    samples = np.fromfile(path, dtype=np.complex64)
    if samples.size == 0:
        raise ValueError("official IQ file is empty")
    return samples


def prepare_official_waveform(path: Path, *, input_rate_hz: int, output_rate_hz: int) -> Waveform:
    samples = load_c64(path)
    if input_rate_hz == output_rate_hz:
        return Waveform(samples, output_rate_hz, "official_iq", {"resample": "none"})
    positions = np.linspace(0, samples.size - 1, round(samples.size * output_rate_hz / input_rate_hz))
    resampled = np.interp(positions, np.arange(samples.size), samples.real) + 1j * np.interp(positions, np.arange(samples.size), samples.imag)
    return Waveform(resampled.astype(np.complex64), output_rate_hz, "official_iq", {"resample": "linear", "input_rate_hz": input_rate_hz, "output_rate_hz": output_rate_hz})

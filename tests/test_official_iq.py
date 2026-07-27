from pathlib import Path

import numpy as np

from rf_transmitter.official_iq import load_c64, prepare_official_waveform


def test_load_c64_keeps_complex_samples_unchanged(tmp_path: Path) -> None:
    source = np.array([1 + 2j, -3 + 4j], dtype=np.complex64)
    path = tmp_path / "official.c64"
    source.tofile(path)
    assert np.array_equal(load_c64(path), source)


def test_native_rate_replay_has_no_resampling_provenance(tmp_path: Path) -> None:
    path = tmp_path / "official.c64"
    np.ones(8, dtype=np.complex64).tofile(path)
    waveform = prepare_official_waveform(path, input_rate_hz=1_000_000, output_rate_hz=1_000_000)
    assert waveform.provenance["resample"] == "none"


def test_rate_change_is_deterministic_and_disclosed(tmp_path: Path) -> None:
    path = tmp_path / "official.c64"
    np.arange(8, dtype=np.float32).astype(np.complex64).tofile(path)
    waveform = prepare_official_waveform(path, input_rate_hz=1_000_000, output_rate_hz=500_000)
    assert waveform.provenance == {"resample": "linear", "input_rate_hz": 1_000_000, "output_rate_hz": 500_000}

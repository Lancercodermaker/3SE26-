import numpy as np

from rf_transmitter.airframe import INTERFERENCE_ACCESS_CODE, build_air_packet
from rf_transmitter.synth import synthesize_air_packets


def test_synthesizes_a_deterministic_unit_magnitude_waveform() -> None:
    packet = build_air_packet(INTERFERENCE_ACCESS_CODE, bytes([0xCC]) * 15)
    first = synthesize_air_packets([packet], bandwidth_hz=940_000)
    second = synthesize_air_packets([packet], bandwidth_hz=940_000)
    assert first.size == 216 * 52 == 11_232
    assert first.dtype == np.complex64
    assert np.allclose(np.abs(first), 1.0, atol=1e-5)
    assert np.array_equal(first, second)

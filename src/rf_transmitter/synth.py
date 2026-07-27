import numpy as np


def gfsk_iq(bits: np.ndarray, *, sample_rate_hz: int, sps: int, bt: float, bandwidth_hz: float) -> np.ndarray:
    if sample_rate_hz != 1_000_000 or sps != 52 or bt != 0.35:
        raise ValueError("only the locked V1.5 synthesis profile is supported")
    symbols = bits.astype(np.float64) * 2.0 - 1.0
    taps_t = np.arange(-2.0, 2.0 + 1.0 / sps, 1.0 / sps)
    taps = np.exp(-2.0 * (np.pi * np.sqrt(np.log(2.0)) / bt * taps_t) ** 2)
    shaped = np.convolve(np.repeat(symbols, sps), taps / taps.sum(), mode="same")
    sensitivity = 2.0 * np.pi * (bandwidth_hz / 2.0 - sample_rate_hz / sps) / sample_rate_hz
    return np.exp(1j * np.cumsum(shaped * sensitivity)).astype(np.complex64)


def synthesize_air_packets(packets: list[bytes], *, bandwidth_hz: float) -> np.ndarray:
    from rf_transmitter.airframe import bytes_to_msb_bits

    if not packets or any(len(packet) != 27 for packet in packets):
        raise ValueError("synthetic input requires one or more 27-byte air packets")
    return gfsk_iq(bytes_to_msb_bits(b"".join(packets)), sample_rate_hz=1_000_000, sps=52, bt=0.35, bandwidth_hz=bandwidth_hz)

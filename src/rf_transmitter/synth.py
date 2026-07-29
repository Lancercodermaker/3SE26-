import hashlib
import json
import re
from pathlib import Path

import numpy as np

from rf_transmitter.airframe import INTERFERENCE_ACCESS_CODE, build_air_packet
from rf_transmitter.models import SyntheticFixtureInput, Waveform, _make_synthetic_fixture_input, source_identity


_PAYLOAD_HEX_RE = re.compile(r"^[0-9a-fA-F]{30}$")


def _reject_duplicate_json_members(pairs: list[tuple[str, object]]) -> dict[str, object]:
    document: dict[str, object] = {}
    for key, value in pairs:
        if key in document:
            raise ValueError(f"duplicate JSON object member: {key}")
        document[key] = value
    return document


def gfsk_iq(bits: np.ndarray, *, sample_rate_hz: int, sps: int, bt: float, bandwidth_hz: float) -> np.ndarray:
    if sample_rate_hz != 1_000_000 or sps != 52 or bt != 0.35:
        raise ValueError("only the locked V1.5 synthesis profile is supported")
    symbols = bits.astype(np.float64) * 2.0 - 1.0
    taps_t = np.arange(-2.0, 2.0 + 1.0 / sps, 1.0 / sps)
    taps = np.exp(-2.0 * (np.pi * np.sqrt(np.log(2.0)) / bt * taps_t) ** 2)
    shaped = np.convolve(np.repeat(symbols, sps), taps / taps.sum(), mode="same")
    sensitivity = 2.0 * np.pi * (bandwidth_hz / 2.0 - sample_rate_hz / sps) / sample_rate_hz
    samples = np.exp(1j * np.cumsum(shaped * sensitivity)).astype(np.complex64)
    peak = float(np.max(np.abs(samples)))
    if peak > 0.0:
        samples = (samples * np.float32(0.999998 / peak)).astype(np.complex64)
    return samples


def synthesize_air_packets(packets: list[bytes], *, bandwidth_hz: float) -> np.ndarray:
    from rf_transmitter.airframe import bytes_to_msb_bits

    if not packets or any(len(packet) != 27 for packet in packets):
        raise ValueError("synthetic input requires one or more 27-byte air packets")
    return gfsk_iq(bytes_to_msb_bits(b"".join(packets)), sample_rate_hz=1_000_000, sps=52, bt=0.35, bandwidth_hz=bandwidth_hz)


def load_synthetic_fixture(path: Path, bandwidth_hz: float = 940_000) -> Waveform:
    """Load a validated JSON payload fixture and synthesize its air packets."""
    fixture_path = Path(path)
    fixture_bytes = fixture_path.read_bytes()
    try:
        document = json.loads(fixture_bytes.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_members)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid synthetic fixture JSON") from exc

    if not isinstance(document, dict) or set(document) != {"payloads_hex"}:
        raise ValueError("synthetic fixture must contain only payloads_hex")
    payloads_hex = document["payloads_hex"]
    if type(payloads_hex) is not list or not payloads_hex:
        raise ValueError("synthetic fixture payloads_hex must be a non-empty list")
    if any(type(payload_hex) is not str or _PAYLOAD_HEX_RE.fullmatch(payload_hex) is None for payload_hex in payloads_hex):
        raise ValueError("synthetic fixture payloads_hex must contain 15-byte hexadecimal strings")

    payloads = [bytes.fromhex(payload_hex) for payload_hex in payloads_hex]
    packets = [build_air_packet(INTERFERENCE_ACCESS_CODE, payload) for payload in payloads]
    samples = synthesize_air_packets(packets, bandwidth_hz=bandwidth_hz)
    resolved_path = fixture_path.resolve()
    samples_sha256 = hashlib.sha256(samples.tobytes(order="C")).hexdigest()
    provenance = {
        "source_kind": "synthetic_vector",
        "vector_id": fixture_path.stem,
        "input_path": str(resolved_path),
        "input_sha256": hashlib.sha256(fixture_bytes).hexdigest(),
        "bandwidth_hz": bandwidth_hz,
        "synthesis_profile": "V1.5",
        "synthesis_version": "1",
        "sample_rate_hz": 1_000_000,
        "sps": 52,
        "bt": 0.35,
        "samples_sha256": samples_sha256,
    }
    capability = _make_synthetic_fixture_input(
        path=resolved_path,
        vector_id=fixture_path.stem,
        sha256=provenance["input_sha256"],
        bandwidth_hz=bandwidth_hz,
        synthesis_profile="V1.5",
        synthesis_version="1",
        sample_rate_hz=1_000_000,
        sps=52,
        bt=0.35,
        samples_sha256=samples_sha256,
    )
    return Waveform(samples, 1_000_000, "synthetic_vector", provenance, capability, samples_sha256=samples_sha256)


def verify_synthetic_waveform(waveform: Waveform) -> dict[str, str]:
    if type(waveform) is not Waveform or waveform.source_kind != "synthetic_vector":
        raise TypeError("verify_synthetic_waveform requires a synthetic Waveform")
    waveform.validate_samples()
    capability = waveform.source_capability
    if type(capability) is not SyntheticFixtureInput:
        raise ValueError("synthetic waveform is not fixture-loader backed")
    expected = load_synthetic_fixture(capability.path, bandwidth_hz=capability.bandwidth_hz)
    if expected.source_capability != capability:
        raise ValueError("synthetic fixture changed since load")
    if expected.samples.size != waveform.samples.size or expected.samples_sha256 != waveform.samples_sha256:
        raise ValueError("synthetic waveform samples do not match fixture")
    return source_identity(waveform.source_kind, waveform.provenance, capability)

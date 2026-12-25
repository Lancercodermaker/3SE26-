import numpy as np
import pytest
from pathlib import Path

from rf_transmitter.airframe import INTERFERENCE_ACCESS_CODE, build_air_packet
from rf_transmitter.synth import (
    load_synthetic_fixture,
    prepare_synthetic_waveform,
    synthesize_air_packets,
    verify_synthetic_waveform,
)


def test_synthesizes_a_deterministic_unit_magnitude_waveform() -> None:
    packet = build_air_packet(INTERFERENCE_ACCESS_CODE, bytes([0xCC]) * 15)
    first = synthesize_air_packets([packet], bandwidth_hz=940_000)
    second = synthesize_air_packets([packet], bandwidth_hz=940_000)
    assert first.size == 216 * 52 == 11_232
    assert first.dtype == np.complex64
    assert np.allclose(np.abs(first), 1.0, atol=1e-5)
    assert np.array_equal(first, second)


def test_synthetic_complex64_peak_stays_below_safety_bound() -> None:
    packet = build_air_packet(INTERFERENCE_ACCESS_CODE, bytes([0xCC]) * 15)
    synthesized = synthesize_air_packets([packet], bandwidth_hz=940_000)
    fixture = load_synthetic_fixture(Path("fixtures/synthetic/cross_packet_0a06.json"))

    assert np.max(np.abs(synthesized)) <= 0.999999
    assert np.max(np.abs(fixture.samples)) <= 0.999999


def test_synthetic_fixture_can_be_resampled_for_pluto_tx() -> None:
    source = load_synthetic_fixture(Path("fixtures/synthetic/cross_packet_0a06.json"))
    prepared = prepare_synthetic_waveform(source, output_rate_hz=2_500_000)

    assert prepared.sample_rate_hz == 2_500_000
    assert prepared.samples.size == round(source.samples.size * 2.5)
    assert prepared.provenance["resample"] == "linear"
    assert prepared.provenance["input_rate_hz"] == 1_000_000
    assert prepared.provenance["output_rate_hz"] == 2_500_000
    verify_synthetic_waveform(prepared)


def test_synthetic_fixture_rejects_duplicate_json_members(tmp_path: Path) -> None:
    fixture = tmp_path / "duplicate.json"
    payload = "00" * 15
    fixture.write_text('{"payloads_hex": ["' + payload + '"], "payloads_hex": []}', encoding="utf-8")

    with pytest.raises(ValueError, match="duplicate"):
        load_synthetic_fixture(fixture)

import hashlib
import json
import pickle
from pathlib import Path

import numpy as np
import pytest

import rf_transmitter.official_iq as official_iq_module
from rf_transmitter.manifest import ManifestError, load_official_iq_manifest
from rf_transmitter.models import OfficialIqInput, Waveform
from rf_transmitter.official_iq import load_c64, prepare_official_waveform, verify_official_waveform


def _load_input(tmp_path: Path, *, sample_rate_hz: int = 1_000_000):
    path = tmp_path / "official.c64"
    np.arange(8, dtype=np.float32).astype(np.complex64).tofile(path)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"id": "oracle-1", "source_kind": "official_iq", "path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "sample_rate_hz": sample_rate_hz, "center_frequency_hz": 433_200_000, "classification": "candidate", "expected": {}}), encoding="utf-8")
    return path, load_official_iq_manifest(manifest)


def test_load_c64_keeps_complex_samples_unchanged(tmp_path: Path) -> None:
    source = np.array([1 + 2j, -3 + 4j], dtype=np.complex64)
    path = tmp_path / "official.c64"
    source.tofile(path)
    assert np.array_equal(load_c64(path), source)


def test_native_rate_replay_has_no_resampling_provenance(tmp_path: Path) -> None:
    path, official_input = _load_input(tmp_path)
    waveform = prepare_official_waveform(official_input, output_rate_hz=1_000_000)
    assert waveform.provenance["resample"] == "none"
    assert waveform.provenance["manifest_id"] == "oracle-1"
    assert waveform.provenance["input_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert waveform.provenance["input_path"] == str(path.resolve())
    assert waveform.provenance["source_kind"] == "official_iq"
    assert waveform.source_capability is official_input


def test_rate_change_is_deterministic_and_disclosed(tmp_path: Path) -> None:
    _, official_input = _load_input(tmp_path)
    waveform = prepare_official_waveform(official_input, output_rate_hz=500_000)
    assert waveform.provenance["resample"] == "linear"
    assert waveform.provenance["input_rate_hz"] == 1_000_000
    assert waveform.provenance["output_rate_hz"] == 500_000
    assert waveform.provenance["resample_algorithm"] == "linear"
    assert waveform.provenance["resample_version"] == "1"
    assert waveform.provenance["output_sample_count"] == waveform.samples.size
    assert waveform.samples_sha256 == hashlib.sha256(waveform.samples.tobytes(order="C")).hexdigest()
    verify_official_waveform(waveform)


def test_waveform_requires_exact_positive_integer_sample_rate() -> None:
    provenance = {"source_kind": "synthetic_vector", "vector_id": "sample-rate", "input_sha256": "0" * 64}
    for sample_rate_hz in (True, 0, 1.5):
        with pytest.raises(ValueError, match="sample_rate"):
            Waveform(np.ones(2, dtype=np.complex64), sample_rate_hz, "synthetic_vector", provenance)


def test_waveform_pickle_round_trip_preserves_digest_and_fields() -> None:
    samples = np.array([1 + 2j, -3 + 4j], dtype=np.complex64)
    provenance = {"source_kind": "synthetic_vector", "vector_id": "pickle", "input_sha256": "0" * 64}
    waveform = Waveform(samples, 1_000_000, "synthetic_vector", provenance)

    restored = pickle.loads(pickle.dumps(waveform))

    assert restored == waveform
    assert restored.samples_sha256 == waveform.samples_sha256


def test_waveform_validates_optional_supplied_sample_digest() -> None:
    samples = np.array([1 + 2j, -3 + 4j], dtype=np.complex64)
    provenance = {"source_kind": "synthetic_vector", "vector_id": "digest", "input_sha256": "0" * 64}
    digest = hashlib.sha256(samples.tobytes(order="C")).hexdigest()

    waveform = Waveform(samples, 1_000_000, "synthetic_vector", provenance, samples_sha256=digest)
    assert waveform.samples_sha256 == digest
    with pytest.raises(ValueError, match="digest"):
        Waveform(samples, 1_000_000, "synthetic_vector", provenance, samples_sha256="0" * 64)


def test_models_exposes_stable_provenance_error() -> None:
    import rf_transmitter.models as models

    assert issubclass(models.ProvenanceError, ValueError)


def test_verify_official_waveform_rejects_samples_not_from_current_recording(tmp_path: Path) -> None:
    path, official_input = _load_input(tmp_path)
    forged = Waveform(
        np.full(8, 99 + 0j, dtype=np.complex64),
        official_input.sample_rate_hz,
        "official_iq",
        {
            "source_kind": "official_iq",
            "manifest_id": official_input.id,
                "input_sha256": official_input.sha256,
                "input_path": str(path.resolve()),
                "resample": "none",
                "resample_algorithm": "none",
                "resample_version": "1",
                "output_sample_count": 8,
            },
        official_input,
    )

    with pytest.raises(ValueError, match="samples"):
        official_iq_module.verify_official_waveform(forged)


@pytest.mark.parametrize("manifest_contents", ["not-json", None])
def test_prepare_normalizes_manifest_boundary_errors(tmp_path: Path, manifest_contents: str | None) -> None:
    recording = tmp_path / "official.c64"
    recording.write_bytes(b"recording")
    manifest = tmp_path / "manifest.json"
    if manifest_contents is None:
        manifest_path = tmp_path / "missing.json"
    else:
        manifest.write_text(manifest_contents, encoding="utf-8")
        manifest_path = manifest
    direct = OfficialIqInput(
        "oracle-1",
        "official_iq",
        recording,
        "0" * 64,
        1_000_000,
        433_200_000,
        "candidate",
        None,
        None,
        manifest_path,
    )

    with pytest.raises(ManifestError):
        prepare_official_waveform(direct, output_rate_hz=1_000_000)


def test_official_replay_rejects_arbitrary_path_even_with_caller_rate(tmp_path: Path) -> None:
    path = tmp_path / "official.c64"
    np.ones(8, dtype=np.complex64).tofile(path)

    with pytest.raises(TypeError):
        prepare_official_waveform(path, input_rate_hz=1_000_000, output_rate_hz=1_000_000)


def test_direct_official_input_is_unverified_and_no_minting_factory_is_exposed(tmp_path: Path) -> None:
    path, loaded = _load_input(tmp_path)
    direct = OfficialIqInput(
        loaded.id,
        "official_iq",
        path,
        loaded.sha256,
        loaded.sample_rate_hz,
        loaded.center_frequency_hz,
        loaded.classification,
        loaded.expected_jam_code,
        loaded.expected_safe_failure_reason,
    )

    assert not hasattr(OfficialIqInput, "_from_verified_manifest")
    with pytest.raises(ManifestError, match="manifest"):
        prepare_official_waveform(direct, output_rate_hz=1_000_000)


def test_direct_input_cannot_inject_loader_capability_with_object_setattr(tmp_path: Path) -> None:
    path, loaded = _load_input(tmp_path)
    direct = OfficialIqInput(
        loaded.id,
        "official_iq",
        path,
        loaded.sha256,
        loaded.sample_rate_hz,
        loaded.center_frequency_hz,
        loaded.classification,
        loaded.expected_jam_code,
        loaded.expected_safe_failure_reason,
    )
    with pytest.raises((AttributeError, TypeError)):
        object.__setattr__(direct, "_loader_capability", object())

    with pytest.raises(ManifestError, match="manifest"):
        prepare_official_waveform(direct, output_rate_hz=1_000_000)


def test_official_input_subclass_cannot_spoof_loader_verification(tmp_path: Path) -> None:
    path, loaded = _load_input(tmp_path)

    class SpoofedOfficialIqInput(OfficialIqInput):
        @property
        def is_verified(self) -> bool:
            return True

    spoofed = SpoofedOfficialIqInput(
        loaded.id,
        "official_iq",
        path,
        loaded.sha256,
        loaded.sample_rate_hz,
        loaded.center_frequency_hz,
        loaded.classification,
        loaded.expected_jam_code,
        loaded.expected_safe_failure_reason,
    )

    with pytest.raises(TypeError, match="verified OfficialIqInput"):
        prepare_official_waveform(spoofed, output_rate_hz=1_000_000)


def test_official_replay_rejects_input_changed_after_manifest_verification(tmp_path: Path) -> None:
    path, official_input = _load_input(tmp_path)
    path.write_bytes(b"changed")

    with pytest.raises(ValueError, match="sha256 mismatch"):
        prepare_official_waveform(official_input, output_rate_hz=1_000_000)


def test_load_c64_rejects_trailing_partial_complex_sample(tmp_path: Path) -> None:
    path = tmp_path / "malformed.c64"
    path.write_bytes(b"\x00" * (np.dtype(np.complex64).itemsize + 1))

    with pytest.raises(ValueError, match="complex64"):
        load_c64(path)


def test_prepare_official_waveform_reads_and_decodes_one_byte_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, official_input = _load_input(tmp_path)
    original_decode = official_iq_module._decode_c64
    decode_calls = 0

    def counted_decode(data: bytes) -> np.ndarray:
        nonlocal decode_calls
        decode_calls += 1
        return original_decode(data)

    monkeypatch.setattr(official_iq_module, "_decode_c64", counted_decode)
    prepare_official_waveform(official_input, output_rate_hz=1_000_000)

    assert decode_calls == 1


def test_direct_official_waveform_requires_loader_source_capability(tmp_path: Path) -> None:
    path, loaded = _load_input(tmp_path)
    provenance = {"source_kind": "official_iq", "manifest_id": loaded.id, "input_sha256": loaded.sha256, "input_path": str(path.resolve()), "resample": "none"}

    with pytest.raises(ValueError, match="capability"):
        Waveform(np.ones(8, dtype=np.complex64), loaded.sample_rate_hz, "official_iq", provenance)


def test_direct_input_is_accepted_only_when_manifest_matches(tmp_path: Path) -> None:
    path, loaded = _load_input(tmp_path)
    direct = OfficialIqInput(
        loaded.id,
        loaded.source_kind,
        loaded.path,
        loaded.sha256,
        loaded.sample_rate_hz,
        loaded.center_frequency_hz,
        loaded.classification,
        loaded.expected_jam_code,
        loaded.expected_safe_failure_reason,
        loaded.manifest_path,
    )

    waveform = prepare_official_waveform(direct, output_rate_hz=1_000_000)

    assert waveform.provenance["input_path"] == str(path.resolve())


def test_forged_input_is_rejected_when_manifest_no_longer_matches(tmp_path: Path) -> None:
    _, loaded = _load_input(tmp_path)
    manifest = loaded.manifest_path
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["id"] = "changed-id"
    manifest.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match="manifest"):
        prepare_official_waveform(loaded, output_rate_hz=1_000_000)


def test_public_official_input_cannot_be_waveform_capability(tmp_path: Path) -> None:
    path, loaded = _load_input(tmp_path)
    public_input = OfficialIqInput(
        loaded.id,
        "official_iq",
        path,
        loaded.sha256,
        loaded.sample_rate_hz,
        loaded.center_frequency_hz,
        loaded.classification,
        loaded.expected_jam_code,
        loaded.expected_safe_failure_reason,
    )
    provenance = {"source_kind": "official_iq", "manifest_id": public_input.id, "input_sha256": public_input.sha256, "input_path": str(public_input.path), "resample": "none"}

    with pytest.raises(ValueError, match="capability"):
        Waveform(np.ones(8, dtype=np.complex64), public_input.sample_rate_hz, "official_iq", provenance, public_input)


def test_waveform_fields_cannot_be_replaced_with_object_setattr(tmp_path: Path) -> None:
    _, official_input = _load_input(tmp_path)
    waveform = prepare_official_waveform(official_input, output_rate_hz=1_000_000)

    with pytest.raises((AttributeError, TypeError)):
        object.__setattr__(waveform, "provenance", {})
    with pytest.raises((AttributeError, TypeError)):
        object.__setattr__(waveform, "source_capability", None)


def test_official_input_make_and_replace_are_disabled(tmp_path: Path) -> None:
    _, official_input = _load_input(tmp_path)

    with pytest.raises(TypeError):
        type(official_input)._make(tuple(official_input))
    with pytest.raises(TypeError):
        official_input._replace(id="forged")


def test_waveform_make_and_replace_are_disabled(tmp_path: Path) -> None:
    _, official_input = _load_input(tmp_path)
    waveform = prepare_official_waveform(official_input, output_rate_hz=1_000_000)

    with pytest.raises(TypeError):
        Waveform._make(tuple(waveform))
    with pytest.raises(TypeError):
        waveform._replace(provenance=dict(waveform.provenance))

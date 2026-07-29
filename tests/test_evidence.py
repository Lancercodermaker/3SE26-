import json
import hashlib
from pathlib import Path

import numpy as np
import pytest

from rf_transmitter.manifest import load_official_iq_manifest
from rf_transmitter.evidence import finalize_evidence
from rf_transmitter.models import OfficialIqInput, Waveform
from rf_transmitter.synth import load_synthetic_fixture


def _synthetic_waveform() -> Waveform:
    return load_synthetic_fixture(Path("fixtures/synthetic/cross_packet_0a06.json"))


def test_evidence_records_one_boolean_result_per_assertion(tmp_path: Path) -> None:
    result = finalize_evidence(tmp_path, waveform=_synthetic_waveform(), profile={}, assertion_name="vector_generated", passed=True)
    assert result.passed is True
    payload = json.loads(result.assertions_path.read_text(encoding="utf-8"))
    identity = {"source_kind": "synthetic_vector", "input_sha256": hashlib.sha256(Path("fixtures/synthetic/cross_packet_0a06.json").read_bytes()).hexdigest()}
    identity["samples_sha256"] = _synthetic_waveform().samples_sha256
    assert payload["source_kind"] == identity["source_kind"]
    assert payload["input_sha256"] == identity["input_sha256"]
    assert payload["samples_sha256"] == identity["samples_sha256"]
    assert payload["assertions"] == [{"name": "vector_generated", "passed": True, **identity}]


def test_fault_evidence_records_safe_failure_reason(tmp_path: Path) -> None:
    result = finalize_evidence(tmp_path, waveform=_synthetic_waveform(), profile={}, assertion_name="hash_verified", passed=False, safe_failure_reason="sha256_mismatch")
    assert result.passed is False
    payload = json.loads(result.assertions_path.read_text(encoding="utf-8"))
    assert payload["safe_failure_reason"] == "sha256_mismatch"
    assert payload["assertions"] == [{
        "name": "hash_verified",
        "passed": False,
        "source_kind": "synthetic_vector",
        "input_sha256": hashlib.sha256(Path("fixtures/synthetic/cross_packet_0a06.json").read_bytes()).hexdigest(),
        "samples_sha256": _synthetic_waveform().samples_sha256,
    }]
    assert "passed" not in payload


def test_evidence_rejects_non_boolean_assertion_before_writing(tmp_path: Path) -> None:
    with pytest.raises(TypeError, match="boolean"):
        finalize_evidence(tmp_path, waveform=_synthetic_waveform(), profile={}, assertion_name="vector_generated", passed=1)
    assert not (tmp_path / "run-0001").exists()


def test_waveform_provenance_cannot_be_replaced_before_evidence(tmp_path: Path) -> None:
    waveform = _synthetic_waveform()

    with pytest.raises((AttributeError, TypeError)):
        object.__setattr__(waveform, "provenance", {"source_kind": "official_iq", "input_sha256": "0" * 64})
    assert not (tmp_path / "run-0001").exists()


def test_evidence_rejects_official_provenance_without_loader_capability(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="capability"):
        Waveform(np.ones(8, dtype=np.complex64), 1_000_000, "official_iq", {"source_kind": "official_iq", "manifest_id": "forged", "input_sha256": "0" * 64, "input_path": "/forged.c64", "resample": "none"})
    assert not (tmp_path / "run-0001").exists()


def test_evidence_rejects_synthetic_waveform_without_fixture_loader_capability(tmp_path: Path) -> None:
    waveform = Waveform(
        np.ones(8, dtype=np.complex64),
        1_000_000,
        "synthetic_vector",
        {"source_kind": "synthetic_vector", "vector_id": "manual", "input_sha256": "0" * 64},
    )

    with pytest.raises(ValueError, match="fixture-loader"):
        finalize_evidence(tmp_path, waveform=waveform, profile={}, assertion_name="manual", passed=True)
    assert not (tmp_path / "run-0001").exists()


def test_waveform_rejects_nested_provenance_values() -> None:
    with pytest.raises(ValueError, match="scalar"):
        Waveform(np.ones(8, dtype=np.complex64), 1_000_000, "synthetic_vector", {"source_kind": "synthetic_vector", "vector_id": "nested", "input_sha256": "0" * 64, "metadata": {"mutable": True}})


def test_evidence_rejects_mutated_samples_after_writeability_is_reenabled(tmp_path: Path) -> None:
    waveform = _synthetic_waveform()
    waveform.samples.flags.writeable = True
    waveform.samples[0] = 0.5 + 0j

    with pytest.raises(ValueError, match="digest"):
        finalize_evidence(tmp_path, waveform=waveform, profile={}, assertion_name="vector_generated", passed=True)
    assert not (tmp_path / "run-0001").exists()


@pytest.mark.parametrize("assertion_name", ["", "   ", 123])
def test_evidence_rejects_invalid_assertion_name(tmp_path: Path, assertion_name: object) -> None:
    with pytest.raises((TypeError, ValueError), match="assertion"):
        finalize_evidence(tmp_path, waveform=_synthetic_waveform(), profile={}, assertion_name=assertion_name, passed=True)


@pytest.mark.parametrize("profile", [[], {"bad": object()}, {"bad": float("nan")}])
def test_evidence_rejects_non_json_profile(tmp_path: Path, profile: object) -> None:
    with pytest.raises((TypeError, ValueError), match="profile"):
        finalize_evidence(tmp_path, waveform=_synthetic_waveform(), profile=profile, assertion_name="vector_generated", passed=True)


def test_evidence_requires_safe_failure_reason_for_failed_assertion(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="safe_failure_reason"):
        finalize_evidence(tmp_path, waveform=_synthetic_waveform(), profile={}, assertion_name="vector_generated", passed=False)


def test_evidence_rejects_forged_official_samples(tmp_path: Path) -> None:
    recording = tmp_path / "official.c64"
    samples = np.arange(8, dtype=np.float32).astype(np.complex64)
    samples.tofile(recording)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"id": "oracle-1", "source_kind": "official_iq", "path": recording.name, "sha256": hashlib.sha256(recording.read_bytes()).hexdigest(), "sample_rate_hz": 1_000_000, "center_frequency_hz": 433_200_000, "classification": "candidate", "expected": {}}), encoding="utf-8")
    official_input = load_official_iq_manifest(manifest)
    waveform = Waveform(
        np.full(8, 99 + 0j, dtype=np.complex64),
        1_000_000,
        "official_iq",
        {"source_kind": "official_iq", "manifest_id": official_input.id, "input_sha256": official_input.sha256, "input_path": str(recording.resolve()), "resample": "none", "resample_algorithm": "none", "resample_version": "1", "output_sample_count": 8},
        official_input,
    )

    with pytest.raises(ValueError, match="samples"):
        finalize_evidence(tmp_path / "evidence", waveform=waveform, profile={}, assertion_name="official_verified", passed=True)


def test_evidence_records_verified_official_identity(tmp_path: Path) -> None:
    recording = tmp_path / "official.c64"
    samples = np.arange(8, dtype=np.float32).astype(np.complex64)
    samples.tofile(recording)
    manifest = tmp_path / "manifest.json"
    input_sha256 = hashlib.sha256(recording.read_bytes()).hexdigest()
    manifest.write_text(json.dumps({"id": "oracle-1", "source_kind": "official_iq", "path": recording.name, "sha256": input_sha256, "sample_rate_hz": 1_000_000, "center_frequency_hz": 433_200_000, "classification": "candidate", "expected": {}}), encoding="utf-8")
    official_input = load_official_iq_manifest(manifest)
    from rf_transmitter.official_iq import prepare_official_waveform

    waveform = prepare_official_waveform(official_input, output_rate_hz=1_000_000)
    result = finalize_evidence(tmp_path / "evidence", waveform=waveform, profile={}, assertion_name="official_verified", passed=True)
    payload = json.loads(result.assertions_path.read_text(encoding="utf-8"))

    assert payload["provenance"]["manifest_id"] == "oracle-1"
    assert payload["provenance"]["input_sha256"] == input_sha256
    assert payload["provenance"]["resample_algorithm"] == "none"
    assert payload["assertions"][0]["source_kind"] == "official_iq"
    assert payload["assertions"][0]["input_sha256"] == input_sha256
    assert payload["assertions"][0]["samples_sha256"] == waveform.samples_sha256


def test_evidence_allocates_the_next_unused_run_directory(tmp_path: Path) -> None:
    first = finalize_evidence(tmp_path, waveform=_synthetic_waveform(), profile={}, assertion_name="first", passed=True)
    second = finalize_evidence(tmp_path, waveform=_synthetic_waveform(), profile={}, assertion_name="second", passed=True)

    assert first.run_dir.name == "run-0001"
    assert second.run_dir.name == "run-0002"
    assert first.assertions_path != second.assertions_path

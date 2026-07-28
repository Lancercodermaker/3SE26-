import hashlib
import json
from pathlib import Path

import pytest

import rf_transmitter.manifest as manifest_module
from rf_transmitter.manifest import ManifestError, load_official_iq_manifest


def test_loads_hash_verified_official_iq(tmp_path: Path) -> None:
    iq = tmp_path / "capture.c64"
    iq.write_bytes(b"official-iq")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"id": "oracle-1", "source_kind": "official_iq", "path": "capture.c64", "sha256": hashlib.sha256(iq.read_bytes()).hexdigest(), "sample_rate_hz": 1_000_000, "center_frequency_hz": 433_200_000, "classification": "confirmed_oracle", "expected": {"jam_code": "fcYqTc"}}), encoding="utf-8")
    loaded = load_official_iq_manifest(manifest)
    assert loaded.source_kind == "official_iq"
    assert loaded.expected_jam_code == "fcYqTc"
    assert loaded.path == iq.resolve()
    assert loaded.manifest_path == manifest.resolve()


def test_public_manifest_loader_does_not_expose_metadata_only_bypass(tmp_path: Path) -> None:
    iq, data = _valid_manifest(tmp_path)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(TypeError, match="verify_recording"):
        load_official_iq_manifest(manifest, verify_recording=False)


def test_manifest_recording_path_is_relative_to_manifest_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest_dir = tmp_path / "manifests"
    manifest_dir.mkdir()
    iq = manifest_dir / "capture.c64"
    iq.write_bytes(b"official-iq")
    manifest = manifest_dir / "manifest.json"
    manifest.write_text(json.dumps({"id": "oracle-1", "source_kind": "official_iq", "path": "capture.c64", "sha256": hashlib.sha256(iq.read_bytes()).hexdigest(), "sample_rate_hz": 1_000_000, "center_frequency_hz": 433_200_000, "classification": "candidate", "expected": {}}), encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    loaded = load_official_iq_manifest(manifest_dir / "manifest.json")

    assert loaded.path == iq.resolve()


def test_rejects_mismatched_recording_hash_before_transmit(tmp_path: Path) -> None:
    iq = tmp_path / "capture.c64"
    iq.write_bytes(b"changed")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"id": "oracle-1", "source_kind": "official_iq", "path": str(iq), "sha256": "0" * 64, "sample_rate_hz": 1_000_000, "center_frequency_hz": 433_200_000, "classification": "fault", "expected": {"safe_failure_reason": "hash_mismatch"}}), encoding="utf-8")
    with pytest.raises(ManifestError, match="sha256 mismatch"):
        load_official_iq_manifest(manifest)


def _valid_manifest(tmp_path: Path) -> tuple[Path, dict]:
    iq = tmp_path / "capture.c64"
    iq.write_bytes(b"official-iq")
    return iq, {"id": "oracle-1", "source_kind": "official_iq", "path": iq.name, "sha256": hashlib.sha256(iq.read_bytes()).hexdigest(), "sample_rate_hz": 1_000_000, "center_frequency_hz": 433_200_000, "classification": "candidate", "expected": {}}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", ""),
        ("id", 123),
        ("source_kind", "synthetic_vector"),
        ("source_kind", 123),
        ("path", ""),
        ("path", 123),
        ("sha256", "not-a-sha256"),
        ("sha256", 123),
        ("sample_rate_hz", 0),
        ("sample_rate_hz", True),
        ("sample_rate_hz", 1.5),
        ("center_frequency_hz", 399_999_999),
        ("center_frequency_hz", 500_000_001),
        ("center_frequency_hz", 433_200_000.0),
        ("classification", "unknown"),
        ("classification", 123),
        ("expected", []),
        ("expected", "invalid"),
    ],
)
def test_rejects_malformed_manifest_fields(tmp_path: Path, field: str, value: object) -> None:
    _, data = _valid_manifest(tmp_path)
    data[field] = value
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ManifestError):
        load_official_iq_manifest(manifest)


@pytest.mark.parametrize("field", ["jam_code", "safe_failure_reason"])
def test_rejects_non_string_expected_fields(tmp_path: Path, field: str) -> None:
    _, data = _valid_manifest(tmp_path)
    data["expected"] = {field: 123}
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ManifestError):
        load_official_iq_manifest(manifest)


def test_normalizes_malformed_json_and_filesystem_errors(tmp_path: Path) -> None:
    malformed = tmp_path / "malformed.json"
    malformed.write_text("not-json", encoding="utf-8")
    with pytest.raises(ManifestError):
        load_official_iq_manifest(malformed)

    _, data = _valid_manifest(tmp_path)
    data["path"] = "missing.c64"
    missing = tmp_path / "missing.json"
    missing.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ManifestError):
        load_official_iq_manifest(missing)


def test_normalizes_path_resolve_runtime_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")

    def raise_runtime_error(self: Path) -> Path:
        raise RuntimeError("resolution loop")

    monkeypatch.setattr(Path, "resolve", raise_runtime_error)
    with pytest.raises(ManifestError):
        load_official_iq_manifest(manifest)


def test_normalizes_json_recursion_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")

    def raise_recursion_error(_: str) -> object:
        raise RecursionError("json nesting too deep")

    monkeypatch.setattr(manifest_module.json, "loads", raise_recursion_error)
    with pytest.raises(ManifestError):
        load_official_iq_manifest(manifest)


@pytest.mark.parametrize(
    ("classification", "expected"),
    [
        ("confirmed_oracle", {}),
        ("confirmed_oracle", {"jam_code": "fcYqTc", "safe_failure_reason": "wrong"}),
        ("fault", {}),
        ("fault", {"jam_code": "fcYqTc", "safe_failure_reason": "wrong"}),
        ("fault", {"safe_failure_reason": ""}),
        ("candidate", {"jam_code": "fcYqTc"}),
        ("candidate", {"jam_code": ""}),
        ("candidate", {"safe_failure_reason": "diagnostic"}),
        ("context_negative", {"jam_code": "fcYqTc"}),
        ("context_negative", {"jam_code": ""}),
        ("context_negative", {"safe_failure_reason": "diagnostic"}),
    ],
)
def test_rejects_classification_expectation_mismatches(tmp_path: Path, classification: str, expected: dict[str, str]) -> None:
    _, data = _valid_manifest(tmp_path)
    data["classification"] = classification
    data["expected"] = expected
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ManifestError, match="expect"):
        load_official_iq_manifest(manifest)

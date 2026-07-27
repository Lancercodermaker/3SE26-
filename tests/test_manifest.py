import hashlib
import json
from pathlib import Path

import pytest

from rf_transmitter.manifest import ManifestError, load_official_iq_manifest


def test_loads_hash_verified_official_iq(tmp_path: Path) -> None:
    iq = tmp_path / "capture.c64"
    iq.write_bytes(b"official-iq")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"id": "oracle-1", "source_kind": "official_iq", "path": str(iq), "sha256": hashlib.sha256(iq.read_bytes()).hexdigest(), "sample_rate_hz": 1_000_000, "center_frequency_hz": 433_200_000, "classification": "confirmed_oracle", "expected": {"jam_code": "fcYqTc"}}), encoding="utf-8")
    loaded = load_official_iq_manifest(manifest)
    assert loaded.source_kind == "official_iq"
    assert loaded.expected_jam_code == "fcYqTc"


def test_rejects_mismatched_recording_hash_before_transmit(tmp_path: Path) -> None:
    iq = tmp_path / "capture.c64"
    iq.write_bytes(b"changed")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"id": "oracle-1", "source_kind": "official_iq", "path": str(iq), "sha256": "0" * 64, "sample_rate_hz": 1_000_000, "center_frequency_hz": 433_200_000, "classification": "fault", "expected": {"safe_failure_reason": "hash_mismatch"}}), encoding="utf-8")
    with pytest.raises(ManifestError, match="sha256 mismatch"):
        load_official_iq_manifest(manifest)

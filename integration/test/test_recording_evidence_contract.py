"""Recording evidence contract tests (L3).

Defines the contract for L3 official recording evidence handling:

- Confirmed oracle recordings use strong key assertions
- Candidate recordings are diagnostic-only, never promoted to confirmed
- Context-negative recordings allow physical decode but require zero JamCode
- Fault recordings fail safely with a reason
- Missing or tampered files are rejected
- Ambiguous classification is rejected
- Hash verification happens before any processing

These are contract tests — they define the behaviour of the recording
evidence system. They do NOT require actual recording files on disk
(other than ephemeral tmp_path files created by the tests).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from integration.wsl_closed_loop.recording_evidence import (
    CANDIDATE,
    CONFIRMED_ORACLE,
    CONTEXT_NEGATIVE,
    FAULT,
    RecordingManifestEntry,
    RecordingHashCache,
    _convert_windows_to_wsl,
    compute_file_hash,
    load_manifest,
    resolve_recording_path,
    validate_evidence_contract,
    verify_entry_hash,
)


# ═══════════════════════════════════════════════════════════════════════════
# Test 1 — Confirmed oracle recordings
# ═══════════════════════════════════════════════════════════════════════════


class TestConfirmedOracleIsStrongAssertion:
    """Confirmed oracle recordings must carry strong key assertions."""

    def test_confirmed_oracle_is_strong_assertion(self):
        """A confirmed oracle entry must have synthetic_key and
        official_conclusion matching expected_jamcodes."""
        entry = RecordingManifestEntry(
            identity="E:\\录波\\oracle\\match_001.bin",
            size=4096,
            mtime="2026-07-19T10:00:00Z",
            sha256="A" * 64,
            classification=CONFIRMED_ORACLE,
            synthetic_key="fcYqTc",
            official_conclusion="jam_code_accepted",
            expected_jamcodes=["fcYqTc"],
        )
        result = validate_evidence_contract(entry)
        assert result["pass"], result["detail"]
        assert "synthetic_key" in result["detail"]
        assert "official_conclusion" in result["detail"]

    def test_confirmed_oracle_missing_key_fails(self):
        """Confirmed oracle without synthetic_key is rejected."""
        entry = RecordingManifestEntry(
            identity="E:\\录波\\oracle\\match_002.bin",
            size=4096,
            mtime="2026-07-19T10:00:00Z",
            sha256="A" * 64,
            classification=CONFIRMED_ORACLE,
            synthetic_key=None,
            official_conclusion="jam_code_accepted",
            expected_jamcodes=["fcYqTc"],
        )
        result = validate_evidence_contract(entry)
        assert not result["pass"]
        assert "synthetic_key" in result["detail"]

    def test_confirmed_oracle_missing_conclusion_fails(self):
        """Confirmed oracle without official_conclusion is rejected."""
        entry = RecordingManifestEntry(
            identity="E:\\录波\\oracle\\match_003.bin",
            size=4096,
            mtime="2026-07-19T10:00:00Z",
            sha256="A" * 64,
            classification=CONFIRMED_ORACLE,
            synthetic_key="fcYqTc",
            official_conclusion=None,
            expected_jamcodes=["fcYqTc"],
        )
        result = validate_evidence_contract(entry)
        assert not result["pass"]
        assert "official_conclusion" in result["detail"]

    def test_confirmed_oracle_wrong_key_fails(self):
        """Confirmed oracle with synthetic_key not in expected_jamcodes fails."""
        entry = RecordingManifestEntry(
            identity="E:\\录波\\oracle\\match_004.bin",
            size=4096,
            mtime="2026-07-19T10:00:00Z",
            sha256="A" * 64,
            classification=CONFIRMED_ORACLE,
            synthetic_key="WRONG1",
            official_conclusion="jam_code_accepted",
            expected_jamcodes=["fcYqTc"],
        )
        result = validate_evidence_contract(entry)
        assert not result["pass"]
        assert "WRONG1" in result["detail"]
        assert "fcYqTc" in result["detail"]


# ═══════════════════════════════════════════════════════════════════════════
# Test 2 — Candidate recordings are diagnostic-only
# ═══════════════════════════════════════════════════════════════════════════


class TestCandidateSamplesAreDiagnosticOnly:
    """Candidate recordings are never promoted to confirmed."""

    def test_candidate_samples_are_diagnostic_only(self):
        """A candidate entry is diagnostic-only."""
        entry = RecordingManifestEntry(
            identity="E:\\录波\\candidate\\sample_001.bin",
            size=2048,
            mtime="2026-07-19T11:00:00Z",
            sha256="B" * 64,
            classification=CANDIDATE,
        )
        result = validate_evidence_contract(entry)
        assert result["pass"], result["detail"]
        # Candidate classification is maintained — no promotion to confirmed
        assert entry.classification == CANDIDATE

    def test_candidate_does_not_require_keys(self):
        """Candidate entries may lack synthetic_key and official_conclusion."""
        entry = RecordingManifestEntry(
            identity="E:\\录波\\candidate\\sample_002.bin",
            size=2048,
            mtime="2026-07-19T11:00:00Z",
            sha256="B" * 64,
            classification=CANDIDATE,
        )
        result = validate_evidence_contract(entry)
        assert result["pass"]
        # Candidate does not enforce strong fields
        assert "diagnostic-only" in result["detail"]


# ═══════════════════════════════════════════════════════════════════════════
# Test 3 — Context-negative recordings
# ═══════════════════════════════════════════════════════════════════════════


class TestContextNegativeAllowsDecodeZeroJamCode:
    """Context-negative recordings allow decode but enforce zero JamCode."""

    def test_context_negative_allows_decode_zero_jamcode(self):
        """Context-negative must have synthetic_key for decode, but enforces
        zero JamCode output."""
        entry = RecordingManifestEntry(
            identity="E:\\录波\\context_negative\\noise_001.bin",
            size=8192,
            mtime="2026-07-19T12:00:00Z",
            sha256="C" * 64,
            classification=CONTEXT_NEGATIVE,
            synthetic_key="diagnostic_key",
        )
        result = validate_evidence_contract(entry)
        assert result["pass"], result["detail"]
        assert "zero JamCode" in result["detail"]
        assert "physical decode" in result["detail"]

    def test_context_negative_missing_key_fails(self):
        """Context-negative without synthetic_key is rejected."""
        entry = RecordingManifestEntry(
            identity="E:\\录波\\context_negative\\noise_002.bin",
            size=8192,
            mtime="2026-07-19T12:00:00Z",
            sha256="C" * 64,
            classification=CONTEXT_NEGATIVE,
            synthetic_key=None,
        )
        result = validate_evidence_contract(entry)
        assert not result["pass"]
        assert "synthetic_key" in result["detail"]


# ═══════════════════════════════════════════════════════════════════════════
# Test 4 — Fault recordings require safe failure reason
# ═══════════════════════════════════════════════════════════════════════════


class TestFaultSamplesRequireSafeFailureReason:
    """Fault recordings must have a documented safe failure reason."""

    def test_fault_samples_require_safe_failure_reason(self):
        """Fault entry must have safe_failure_reason set."""
        entry = RecordingManifestEntry(
            identity="E:\\录波\\fault\\hw_timeout_001.bin",
            size=1024,
            mtime="2026-07-19T13:00:00Z",
            sha256="D" * 64,
            classification=FAULT,
            safe_failure_reason="Hardware timeout — no JamCode was transmitted",
        )
        result = validate_evidence_contract(entry)
        assert result["pass"], result["detail"]
        assert "safe_failure_reason" in result["detail"]

    def test_fault_without_reason_fails(self):
        """Fault entry without safe_failure_reason is rejected."""
        entry = RecordingManifestEntry(
            identity="E:\\录波\\fault\\hw_timeout_002.bin",
            size=1024,
            mtime="2026-07-19T13:00:00Z",
            sha256="D" * 64,
            classification=FAULT,
            safe_failure_reason=None,
        )
        result = validate_evidence_contract(entry)
        assert not result["pass"]
        assert "safe_failure_reason" in result["detail"]


# ═══════════════════════════════════════════════════════════════════════════
# Test 5 — Missing recording file
# ═══════════════════════════════════════════════════════════════════════════


class TestRejectMissingRecordingFile:
    """A nonexistent recording file is rejected."""

    def test_reject_missing_recording_file(self, tmp_path):
        """A non-existent recording file raises FileNotFoundError."""
        manifest_path = tmp_path / "manifest.json"
        manifest_path.write_text(
            json.dumps([
                {
                    "identity": "E:\\录波\\nonexistent\\missing.bin",
                    "size": 0,
                    "mtime": "2026-07-19T00:00:00Z",
                    "sha256": "E" * 64,
                    "classification": CONFIRMED_ORACLE,
                    "synthetic_key": "K1K1K1",
                    "official_conclusion": "jam_code_accepted",
                }
            ]),
            encoding="utf-8",
        )
        entries = load_manifest(manifest_path)
        assert len(entries) == 1

        entry = entries[0]
        result = verify_entry_hash(entry, tmp_path / "nonexistent.bin")
        assert not result["pass"]
        assert "not found" in result["detail"].lower()

    def test_resolve_missing_recording_raises(self, tmp_path):
        """resolve_recording_path raises FileNotFoundError for missing files."""
        with pytest.raises(FileNotFoundError, match="Recording file not found"):
            resolve_recording_path(
                str(tmp_path / "ghost.bin"),
                search_roots=[],
            )


# ═══════════════════════════════════════════════════════════════════════════
# Test 6 — Wrong hash / renamed file
# ═══════════════════════════════════════════════════════════════════════════


class TestRejectWrongHashRenamedFile:
    """A file with a wrong hash (renamed or tampered) is rejected."""

    def test_reject_wrong_hash_renamed_file(self, tmp_path):
        """A file with a hash that does not match the manifest is rejected."""
        real_file = tmp_path / "real_recording.bin"
        real_file.write_bytes(b"test data for hash verification")

        entry = RecordingManifestEntry(
            identity=str(real_file),
            size=real_file.stat().st_size,
            mtime="2026-07-19T00:00:00Z",
            sha256="F" * 64,  # Wrong hash — not the real file's hash
            classification=CONFIRMED_ORACLE,
            synthetic_key="K2K2K2",
            official_conclusion="jam_code_accepted",
        )

        result = verify_entry_hash(entry, real_file)
        assert not result["pass"]
        assert "Hash mismatch" in result["detail"]

    def test_hash_match_succeeds(self, tmp_path):
        """A file with the correct hash passes verification."""
        content = b"golden recording data"
        recording_path = tmp_path / "golden.bin"
        recording_path.write_bytes(content)
        expected_hash = compute_file_hash(recording_path)

        entry = RecordingManifestEntry(
            identity=str(recording_path),
            size=recording_path.stat().st_size,
            mtime="2026-07-19T00:00:00Z",
            sha256=expected_hash,
            classification=CANDIDATE,
        )

        result = verify_entry_hash(entry, recording_path)
        assert result["pass"], result["detail"]


# ═══════════════════════════════════════════════════════════════════════════
# Test 7 — Ambiguous classification
# ═══════════════════════════════════════════════════════════════════════════


class TestRejectAmbiguousClassification:
    """An ambiguously classified entry is rejected at manifest load."""

    def test_reject_ambiguous_classification(self, tmp_path):
        """Invalid classification raises ValueError during manifest load."""
        manifest_path = tmp_path / "bad_manifest.json"
        manifest_path.write_text(
            json.dumps([
                {
                    "identity": "some_recording.bin",
                    "sha256": "G" * 64,
                    "classification": "unknown_type",
                }
            ]),
            encoding="utf-8",
        )

        with pytest.raises(ValueError, match="invalid classification"):
            load_manifest(manifest_path)

    def test_reject_missing_classification(self, tmp_path):
        """Empty classification raises ValueError."""
        manifest_path = tmp_path / "no_class_manifest.json"
        manifest_path.write_text(
            json.dumps([
                {
                    "identity": "some_recording.bin",
                    "sha256": "G" * 64,
                    "classification": "",
                }
            ]),
            encoding="utf-8",
        )

        with pytest.raises(ValueError, match="invalid classification"):
            load_manifest(manifest_path)

    def test_reject_malformed_json(self, tmp_path):
        """Malformed JSON raises ValueError."""
        manifest_path = tmp_path / "corrupt.json"
        manifest_path.write_text("not json at all", encoding="utf-8")

        with pytest.raises(ValueError, match="Invalid JSON"):
            load_manifest(manifest_path)


# ═══════════════════════════════════════════════════════════════════════════
# Test 8 — Hash verified before replay
# ═══════════════════════════════════════════════════════════════════════════


class TestManifestHashVerifiedBeforeReplay:
    """Hash verification must happen before any evidence processing."""

    def test_manifest_hash_verified_before_replay(self, tmp_path):
        """Full pipeline: hash verification gates all further processing."""
        # Create a valid recording file
        content = b"recording data for replay test"
        recording_path = tmp_path / "replay_test.bin"
        recording_path.write_bytes(content)
        expected_hash = compute_file_hash(recording_path)

        entry = RecordingManifestEntry(
            identity=str(recording_path),
            size=recording_path.stat().st_size,
            mtime="2026-07-19T00:00:00Z",
            sha256=expected_hash,
            classification=CONFIRMED_ORACLE,
            synthetic_key="K3K3K3",
            official_conclusion="jam_code_accepted",
        )

        # Step 1: hash verification must pass first
        hash_result = verify_entry_hash(entry, recording_path)
        assert hash_result["pass"], (
            f"Hash must be verified before processing: {hash_result['detail']}"
        )

        # Step 2: evidence contract validation can proceed
        contract_result = validate_evidence_contract(entry)
        assert contract_result["pass"], (
            f"Evidence contract validation after hash verification: "
            f"{contract_result['detail']}"
        )

        # After tampering, hash verification must fail (gate)
        recording_path.write_bytes(b"tampered data")
        hash_after_tamper = verify_entry_hash(entry, recording_path)
        assert not hash_after_tamper["pass"], (
            "Hash verification must detect tampering before any processing"
        )

    def test_hash_verified_before_classification(self, tmp_path):
        """Hash must be verified even before checking classification rules."""
        content = b"pre-classification test data"
        recording_path = tmp_path / "pre_class.bin"
        recording_path.write_bytes(content)

        entry = RecordingManifestEntry(
            identity=str(recording_path),
            size=recording_path.stat().st_size,
            mtime="2026-07-19T00:00:00Z",
            sha256="Z" * 64,  # Deliberately wrong
            classification=CANDIDATE,  # Would pass contract, but hash fails first
        )

        # Hash failure blocks before reaching contract validation
        hash_result = verify_entry_hash(entry, recording_path)
        assert not hash_result["pass"]
        # Contract validation is not reached due to hash failure


# ═══════════════════════════════════════════════════════════════════════════
# Path conversion tests
# ═══════════════════════════════════════════════════════════════════════════


class TestPathConversion:
    """Windows-to-WSL path conversion for recording files."""

    def test_windows_to_wsl_path(self):
        """E:\\录波\\raw_data.bin → /mnt/e/录波/raw_data.bin"""
        result = _convert_windows_to_wsl("E:\\录波\\raw_data.bin")
        assert result == "/mnt/e/录波/raw_data.bin"

    def test_unix_path_unchanged(self):
        """A Unix-style path should remain unchanged."""
        result = _convert_windows_to_wsl("/mnt/e/录波/raw_data.bin")
        assert result == "/mnt/e/录波/raw_data.bin"

    def test_drive_d_conversion(self):
        """D:\\path\\to\\file → /mnt/d/path/to/file"""
        result = _convert_windows_to_wsl("D:\\path\\to\\file.bin")
        assert result == "/mnt/d/path/to/file.bin"

    def test_simple_backslash_path(self):
        """C:\\foo\\bar → /mnt/c/foo/bar"""
        result = _convert_windows_to_wsl("C:\\foo\\bar")
        assert result == "/mnt/c/foo/bar"

    def test_forward_slash_windows_path(self):
        """C:/foo/bar → /mnt/c/foo/bar"""
        result = _convert_windows_to_wsl("C:/foo/bar")
        assert result == "/mnt/c/foo/bar"


# ═══════════════════════════════════════════════════════════════════════════
# Hash cache tests
# ═══════════════════════════════════════════════════════════════════════════


class TestRecordingHashCache:
    """RecordingHashCache mirrors FileHashCache from evidence.py."""

    def test_cache_hit(self):
        cache = RecordingHashCache()
        cache.set("recording.bin", 4096, "2026-07-19T00:00:00Z", "HASHVAL")
        result = cache.get("recording.bin", 4096, "2026-07-19T00:00:00Z")
        assert result == "HASHVAL"

    def test_cache_miss_on_different_size(self):
        cache = RecordingHashCache()
        cache.set("recording.bin", 4096, "2026-07-19T00:00:00Z", "HASHVAL")
        result = cache.get("recording.bin", 8192, "2026-07-19T00:00:00Z")
        assert result is None

    def test_cache_miss_on_different_identity(self):
        cache = RecordingHashCache()
        cache.set("recording_a.bin", 4096, "2026-07-19T00:00:00Z", "HASH_A")
        result = cache.get("recording_b.bin", 4096, "2026-07-19T00:00:00Z")
        assert result is None

    def test_cache_clear(self):
        cache = RecordingHashCache()
        cache.set("recording.bin", 4096, "2026-07-19T00:00:00Z", "HASHVAL")
        cache.clear()
        result = cache.get("recording.bin", 4096, "2026-07-19T00:00:00Z")
        assert result is None


# ═══════════════════════════════════════════════════════════════════════════
# Manifest loading edge cases
# ═══════════════════════════════════════════════════════════════════════════


class TestManifestLoading:
    """Various manifest loading scenarios."""

    def test_load_top_level_array(self, tmp_path):
        """A top-level JSON array is accepted as manifest."""
        manifest_path = tmp_path / "array_manifest.json"
        manifest_path.write_text(
            json.dumps([
                {
                    "identity": "recording_001.bin",
                    "sha256": "H" * 64,
                    "classification": CANDIDATE,
                }
            ]),
            encoding="utf-8",
        )
        entries = load_manifest(manifest_path)
        assert len(entries) == 1

    def test_load_object_with_recordings_key(self, tmp_path):
        """An object with a 'recordings' key is accepted."""
        manifest_path = tmp_path / "object_manifest.json"
        manifest_path.write_text(
            json.dumps({
                "schema_version": 1,
                "recordings": [
                    {
                        "identity": "recording_002.bin",
                        "sha256": "I" * 64,
                        "classification": CANDIDATE,
                    }
                ],
            }),
            encoding="utf-8",
        )
        entries = load_manifest(manifest_path)
        assert len(entries) == 1

    def test_load_manifest_file_not_found(self, tmp_path):
        """Missing manifest file raises FileNotFoundError."""
        with pytest.raises(FileNotFoundError, match="Recording manifest not found"):
            load_manifest(tmp_path / "does_not_exist.json")

    def test_empty_entries_list(self, tmp_path):
        """An empty recordings list returns an empty list."""
        manifest_path = tmp_path / "empty_manifest.json"
        manifest_path.write_text(
            json.dumps({"recordings": []}),
            encoding="utf-8",
        )
        entries = load_manifest(manifest_path)
        assert len(entries) == 0

    def test_entry_missing_identity(self, tmp_path):
        """An entry without identity raises ValueError."""
        manifest_path = tmp_path / "no_identity.json"
        manifest_path.write_text(
            json.dumps([
                {
                    "sha256": "J" * 64,
                    "classification": CANDIDATE,
                }
            ]),
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="missing 'identity'"):
            load_manifest(manifest_path)

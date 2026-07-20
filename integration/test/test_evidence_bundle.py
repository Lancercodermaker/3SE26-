"""Tests for evidence bundle contract (Task 10).

Tests cover:
  - Required artifacts presence
  - Repository commit + scenario hash binding
  - Dirty repo refuses collection
  - assertions.json is sole pass/fail authority
  - SHA-256 hash verification
"""

import hashlib
import json
import subprocess
import time
from pathlib import Path

import pytest

from integration.wsl_closed_loop.evidence import (
    EvidenceBundle,
    FileHashCache,
    clear_hash_cache,
    _global_file_hash_cache,
)
from integration.wsl_closed_loop.assertions import (
    assert_zero_jamcode_pregame,
    assert_no_post_end_output,
    assert_exact_key_send_count,
    assert_level_progression,
    run_all_assertions,
    assertions_pass,
)


# ═══════════════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════════════


def _create_dummy_evidence_files(bundle_dir: Path) -> None:
    """Create all required artifact files for testing."""
    bundle_dir.mkdir(parents=True, exist_ok=True)
    for artifact in EvidenceBundle.REQUIRED_ARTIFACTS:
        path = bundle_dir / artifact
        if artifact.endswith(".json"):
            path.write_text('{"dummy": true}', encoding="utf-8")
        elif artifact.endswith(".yaml"):
            path.write_text("events: []\n", encoding="utf-8")
        elif artifact.endswith(".bin"):
            path.write_bytes(b"\x00" * 16)
        elif artifact.endswith(".jsonl"):
            path.write_text('{"line": 1}\n', encoding="utf-8")
        elif artifact.endswith(".log"):
            path.write_text("log entry\n", encoding="utf-8")


def _make_context_trace() -> list:
    """Create a valid context trace with pregame + in_match + ended."""
    return [
        {
            "event_id": "offline",
            "phase": "offline",
            "game_progress": 0,
            "radar_level": 0,
            "key_mutable": False,
            "referee_online": False,
            "key": None,
            "key_sent": False,
        },
        {
            "event_id": "pregame_l3",
            "phase": "pregame_self_check",
            "game_progress": 2,
            "radar_level": 3,
            "key_mutable": False,
            "referee_online": True,
            "key": None,
            "key_sent": False,
        },
        {
            "event_id": "pregame_l1",
            "phase": "pregame_ready",
            "game_progress": 2,
            "radar_level": 1,
            "key_mutable": False,
            "referee_online": True,
            "key": None,
            "key_sent": False,
        },
        {
            "event_id": "in_match_k1",
            "phase": "in_match",
            "game_progress": 4,
            "radar_level": 1,
            "key_mutable": True,
            "referee_online": True,
            "key": "ABC123",
            "key_sent": True,
        },
        {
            "event_id": "in_match_k2",
            "phase": "in_match",
            "game_progress": 4,
            "radar_level": 2,
            "key_mutable": True,
            "referee_online": True,
            "key": "DEF456",
            "key_sent": True,
        },
        {
            "event_id": "in_match_k3",
            "phase": "in_match",
            "game_progress": 4,
            "radar_level": 3,
            "key_mutable": True,
            "referee_online": True,
            "key": "GHI789",
            "key_sent": True,
        },
        {
            "event_id": "ended",
            "phase": "ended",
            "game_progress": 5,
            "radar_level": 0,
            "key_mutable": False,
            "referee_online": False,
            "key": None,
            "key_sent": False,
        },
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# Required artifacts tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestRequiredArtifactsPresent:
    """All 14 required artifacts must be present and non-empty."""

    def test_required_artifacts_present(self, tmp_path):
        """After creating all files, is_complete returns True."""
        bundle_dir = tmp_path / "complete_bundle"
        _create_dummy_evidence_files(bundle_dir)

        bundle = EvidenceBundle(bundle_dir)
        assert bundle.is_complete(), (
            f"Missing artifacts: {bundle.missing_artifacts()}"
        )

    def test_missing_artifact_detected(self, tmp_path):
        """is_complete returns False when an artifact is missing."""
        bundle_dir = tmp_path / "incomplete_bundle"
        _create_dummy_evidence_files(bundle_dir)

        # Remove one artifact
        (bundle_dir / "run.json").unlink()

        bundle = EvidenceBundle(bundle_dir)
        assert not bundle.is_complete()
        assert "run.json" in bundle.missing_artifacts()

    def test_empty_artifact_detected(self, tmp_path):
        """is_complete returns False when an artifact is empty."""
        bundle_dir = tmp_path / "empty_bundle"
        _create_dummy_evidence_files(bundle_dir)

        # Make one artifact empty
        (bundle_dir / "run.json").write_text("", encoding="utf-8")

        bundle = EvidenceBundle(bundle_dir)
        assert not bundle.is_complete()
        assert any("run.json" in m for m in bundle.missing_artifacts())

    def test_all_required_artifact_names(self):
        """The REQUIRED_ARTIFACTS list matches the design spec."""
        required = set(EvidenceBundle.REQUIRED_ARTIFACTS)
        expected = {
            "run.json",
            "doctor.json",
            "scenario.yaml",
            "processes.json",
            "ros_topics.json",
            "serial_rx.bin",
            "serial_tx.bin",
            "radar_context.jsonl",
            "jam_code.jsonl",
            "receiver.log",
            "radar.log",
            "referee_simulator.log",
            "assertions.json",
            "artifact_sha256.json",
        }
        assert required == expected


class TestFinalize:
    """EvidenceBundle.finalize() writes artifact_sha256.json."""

    def test_finalize_writes_manifest(self, tmp_path):
        """finalize() creates artifact_sha256.json with all hashes."""
        bundle_dir = tmp_path / "finalize_test"
        _create_dummy_evidence_files(bundle_dir)

        bundle = EvidenceBundle(bundle_dir)
        ok = bundle.finalize()
        assert ok

        manifest_path = bundle_dir / "artifact_sha256.json"
        assert manifest_path.is_file()

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["schema_version"] == 1
        # artifact_sha256.json is NOT included in its own hash (avoids circular dependency)
        expected_count = len(EvidenceBundle.REQUIRED_ARTIFACTS) - 1
        assert len(manifest["artifacts"]) == expected_count
        for artifact in EvidenceBundle.REQUIRED_ARTIFACTS:
            if artifact == "artifact_sha256.json":
                continue
            assert artifact in manifest["artifacts"], f"Missing hash for {artifact}"
            assert len(manifest["artifacts"][artifact]) == 64  # SHA-256 is 64 hex chars

    def test_finalize_fails_on_incomplete(self, tmp_path):
        """finalize() returns False when artifacts are missing."""
        bundle_dir = tmp_path / "incomplete_finalize"

        # Only create half the files
        bundle_dir.mkdir(parents=True)
        (bundle_dir / "run.json").write_text("{}", encoding="utf-8")

        bundle = EvidenceBundle(bundle_dir)
        ok = bundle.finalize()
        assert not ok


# ═══════════════════════════════════════════════════════════════════════════════
# Binding tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestBindCommitAndScenarioHash:
    """Evidence binds repo commit and scenario hash."""

    def test_bind_commit_and_scenario_hash(self, tmp_path):
        """Binding includes repo_commit and scenario_sha256."""
        bundle_dir = tmp_path / "bind_test"
        _create_dummy_evidence_files(bundle_dir)

        # Create a scenario file
        scenario_path = tmp_path / "scenario.yaml"
        scenario_path.write_text("events: []\n", encoding="utf-8")

        # Create a fake git repo
        repo_root = tmp_path / "fake_repo"
        repo_root.mkdir()
        subprocess.run(
            ["git", "init"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "config", "user.email", "test@test.com"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "Test"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        (repo_root / "README.md").write_text("# test\n")
        subprocess.run(
            ["git", "add", "-A"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "commit", "-m", "initial"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )

        bundle = EvidenceBundle(bundle_dir)
        binding = bundle.bind_commit_and_scenario_hash(repo_root, scenario_path)

        assert "repo_commit" in binding
        assert len(binding["repo_commit"]) == 40  # Full SHA-1
        assert "scenario_sha256" in binding
        assert len(binding["scenario_sha256"]) == 64

        # Run metadata should have been updated
        run_data = json.loads((bundle_dir / "run.json").read_text(encoding="utf-8"))
        assert "repo_commit" in run_data

    def test_dirty_repo_refuses_collect(self, tmp_path):
        """Uncommitted changes prevent evidence finalization."""
        bundle_dir = tmp_path / "dirty_test"
        _create_dummy_evidence_files(bundle_dir)

        scenario_path = tmp_path / "scenario.yaml"
        scenario_path.write_text("events: []\n", encoding="utf-8")

        # Create a repo with uncommitted changes
        repo_root = tmp_path / "dirty_repo"
        repo_root.mkdir()
        subprocess.run(
            ["git", "init"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "config", "user.email", "test@test.com"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "Test"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        (repo_root / "README.md").write_text("# test\n")
        subprocess.run(
            ["git", "add", "-A"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        subprocess.run(
            ["git", "commit", "-m", "initial"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )

        # Make an uncommitted change
        (repo_root / "README.md").write_text("# dirty\n")

        bundle = EvidenceBundle(bundle_dir)
        with pytest.raises(RuntimeError, match="uncommitted"):
            bundle.bind_commit_and_scenario_hash(repo_root, scenario_path)


# ═══════════════════════════════════════════════════════════════════════════════
# Assertions authority tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestAssertionsIsPassFailAuthority:
    """assertions.json is the sole pass/fail authority."""

    def test_assertions_is_pass_fail_authority(self, tmp_path):
        """assertions.json contains pass/fail verdict and is machine-readable."""
        bundle_dir = tmp_path / "assertion_test"
        bundle_dir.mkdir(parents=True)

        trace = _make_context_trace()
        bundle = EvidenceBundle(bundle_dir)
        results = bundle.collect_assertions(
            trace, expected_key_count=3, expected_levels=[0, 3, 1, 2, 3, 0]
        )

        # Verify assertions.json was written
        assertions_path = bundle_dir / "assertions.json"
        assert assertions_path.is_file()

        data = json.loads(assertions_path.read_text(encoding="utf-8"))
        assert "results" in data
        assert "pass" in data
        assert "timestamp" in data
        assert isinstance(data["pass"], bool)
        assert data["pass"] is True  # valid trace should pass all

    def test_assertions_detect_pregame_jamcode(self):
        """Pregame JamCode is detected as failure."""
        trace = [
            {
                "event_id": "bad",
                "phase": "pregame_self_check",
                "key_sent": True,
                "game_progress": 2,
                "radar_level": 3,
                "referee_online": True,
            },
        ]
        result = assert_zero_jamcode_pregame(trace)
        assert result["pass"] is False
        assert "JamCode sent during pregame" in result["detail"]

    def test_assertions_detect_post_end_jamcode(self):
        """Post-end JamCode is detected as failure."""
        trace = [
            {
                "event_id": "ended",
                "phase": "ended",
                "key_sent": False,
                "game_progress": 5,
                "radar_level": 0,
                "referee_online": False,
            },
            {
                "event_id": "bad",
                "phase": "ended",
                "key_sent": True,
                "game_progress": 5,
                "radar_level": 0,
                "referee_online": False,
            },
        ]
        result = assert_no_post_end_output(trace)
        assert result["pass"] is False
        assert "JamCode sent after match end" in result["detail"]

    def test_key_count_mismatch_detected(self):
        """Exact key count mismatch is detected."""
        trace = [
            {"event_id": "e1", "key_sent": True, "phase": "in_match"},
            {"event_id": "e2", "key_sent": False, "phase": "ended"},
        ]
        result = assert_exact_key_send_count(trace, expected=3)
        assert result["pass"] is False
        assert "Expected 3" in result["detail"]
        assert "got 1" in result["detail"]

    def test_level_progression_match(self):
        """Level progression matching works."""
        trace = [
            {"event_id": "e1", "radar_level": 0, "phase": "offline", "key_sent": False},
            {"event_id": "e2", "radar_level": 3, "phase": "pregame_self_check", "key_sent": False},
            {"event_id": "e3", "radar_level": 1, "phase": "pregame_ready", "key_sent": False},
            {"event_id": "e4", "radar_level": 1, "phase": "in_match", "key_sent": True},
            {"event_id": "e5", "radar_level": 2, "phase": "in_match", "key_sent": True},
            {"event_id": "e6", "radar_level": 3, "phase": "in_match", "key_sent": True},
            {"event_id": "e7", "radar_level": 0, "phase": "ended", "key_sent": False},
        ]
        result = assert_level_progression(trace, expected_levels=[0, 3, 1, 2, 3, 0])
        assert result["pass"] is True

    def test_level_progression_mismatch(self):
        """Missing expected level is detected."""
        trace = [
            {"event_id": "e1", "radar_level": 0, "phase": "offline", "key_sent": False},
            {"event_id": "e2", "radar_level": 1, "phase": "in_match", "key_sent": True},
            {"event_id": "e3", "radar_level": 0, "phase": "ended", "key_sent": False},
        ]
        result = assert_level_progression(trace, expected_levels=[0, 3, 1, 0])
        assert result["pass"] is False

    def test_run_all_assertions_collects_all(self):
        """run_all_assertions returns results for all standard checks."""
        trace = _make_context_trace()
        results = run_all_assertions(
            trace, expected_key_count=3, expected_levels=[0, 3, 1, 2, 3, 0]
        )
        # Should have at least 6 assertions (4 standard + key_count + level_progression)
        assert len(results) >= 6
        assert all("pass" in r for r in results)
        assert all("assertion" in r for r in results)
        assert assertions_pass(results)


# ═══════════════════════════════════════════════════════════════════════════════
# Hash verification tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestHashVerification:
    """SHA-256 manifest verification."""

    def test_hash_verification(self, tmp_path):
        """artifact_sha256.json entries verified against actual files."""
        bundle_dir = tmp_path / "hash_test"
        _create_dummy_evidence_files(bundle_dir)

        bundle = EvidenceBundle(bundle_dir)
        ok = bundle.finalize()
        assert ok

        # Verify hashes
        valid, mismatches = bundle.verify_hashes()
        assert valid
        assert len(mismatches) == 0

    def test_hash_verification_detects_tampering(self, tmp_path):
        """Modified files are detected by verify_hashes."""
        bundle_dir = tmp_path / "tamper_test"
        _create_dummy_evidence_files(bundle_dir)

        bundle = EvidenceBundle(bundle_dir)
        ok = bundle.finalize()
        assert ok

        # Tamper with a file
        (bundle_dir / "run.json").write_text('{"tampered": true}', encoding="utf-8")

        valid, mismatches = bundle.verify_hashes()
        assert not valid
        assert any("run.json" in m for m in mismatches)

    def test_hash_verification_detects_missing_file(self, tmp_path):
        """Missing files are detected by verify_hashes."""
        bundle_dir = tmp_path / "missing_test"
        _create_dummy_evidence_files(bundle_dir)

        bundle = EvidenceBundle(bundle_dir)
        ok = bundle.finalize()
        assert ok

        # Delete a file
        (bundle_dir / "run.json").unlink()

        valid, mismatches = bundle.verify_hashes()
        assert not valid
        assert any("run.json" in m for m in mismatches)


# ═══════════════════════════════════════════════════════════════════════════════
# Collection method tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestCollectionMethods:
    """EvidenceBundle collection methods work correctly."""

    def test_collect_scenario(self, tmp_path):
        """collect_scenario copies the YAML file."""
        bundle_dir = tmp_path / "collect_scenario"
        src = tmp_path / "src.yaml"
        src.write_text("events:\n  - id: ev1\n", encoding="utf-8")

        bundle = EvidenceBundle(bundle_dir)
        bundle.collect_scenario(src)

        dest = bundle_dir / "scenario.yaml"
        assert dest.is_file()
        assert dest.read_text(encoding="utf-8") == src.read_text(encoding="utf-8")

    def test_collect_context_trace(self, tmp_path):
        """collect_context_trace writes radar_context.jsonl."""
        bundle_dir = tmp_path / "collect_context"
        trace = _make_context_trace()

        bundle = EvidenceBundle(bundle_dir)
        bundle.collect_context_trace(trace)

        dest = bundle_dir / "radar_context.jsonl"
        assert dest.is_file()
        lines = dest.read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) == len(trace)

    def test_collect_jam_code_trace(self, tmp_path):
        """collect_jam_code_trace writes jam_code.jsonl."""
        bundle_dir = tmp_path / "collect_jamcode"
        jam_trace = [
            {"level": 1, "key": "ABC123", "valid": True},
            {"level": 2, "key": "DEF456", "valid": True},
        ]

        bundle = EvidenceBundle(bundle_dir)
        bundle.collect_jam_code_trace(jam_trace)

        dest = bundle_dir / "jam_code.jsonl"
        assert dest.is_file()
        lines = dest.read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) == 2

    def test_collect_processes(self, tmp_path):
        """collect_processes writes processes.json."""
        bundle_dir = tmp_path / "collect_procs"
        summary = {
            "receiver": {"pid": 1234, "exit_code": 0},
            "radar": {"pid": 1235, "exit_code": 0},
        }

        bundle = EvidenceBundle(bundle_dir)
        bundle.collect_processes(summary)

        dest = bundle_dir / "processes.json"
        assert dest.is_file()
        data = json.loads(dest.read_text(encoding="utf-8"))
        assert "receiver" in data
        assert data["receiver"]["pid"] == 1234

    def test_collect_ros_topics(self, tmp_path):
        """collect_ros_topics writes ros_topics.json."""
        bundle_dir = tmp_path / "collect_topics"
        topics = {"/judge/radar_context": {"type": "RadarContext", "count": 42}}

        bundle = EvidenceBundle(bundle_dir)
        bundle.collect_ros_topics(topics)

        dest = bundle_dir / "ros_topics.json"
        assert dest.is_file()

    def test_collect_serial_buffers(self, tmp_path):
        """collect_serial_buffers writes .bin files."""
        bundle_dir = tmp_path / "collect_serial"
        rx = b"\xA5" * 100
        tx = b"\xA5" * 200

        bundle = EvidenceBundle(bundle_dir)
        bundle.collect_serial_buffers(rx, tx)

        assert (bundle_dir / "serial_rx.bin").read_bytes() == rx
        assert (bundle_dir / "serial_tx.bin").read_bytes() == tx

    def test_write_run_metadata(self, tmp_path):
        """write_run_metadata writes run.json."""
        bundle_dir = tmp_path / "collect_meta"
        metadata = {
            "run_id": "run_001",
            "scenario": "compressed_full_match",
            "ros_domain_id": 42,
            "timestamp": time.time(),
        }

        bundle = EvidenceBundle(bundle_dir)
        bundle.write_run_metadata(metadata)

        dest = bundle_dir / "run.json"
        assert dest.is_file()
        data = json.loads(dest.read_text(encoding="utf-8"))
        assert data["run_id"] == "run_001"

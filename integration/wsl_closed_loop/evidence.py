"""Immutable evidence bundle for one closed-loop run.

Collects, verifies, and finalizes all required artifacts from a run.
Binds evidence to repository commit, scenario hash, and WSL environment.
Produces a SHA-256 manifest for tamper-evident storage.

Evidence contract (design spec section 9):
    run.json              — run metadata
    doctor.json           — WSL environment
    scenario.yaml         — input scenario
    processes.json        — process lifecycle
    ros_topics.json       — ROS topic records
    serial_rx.bin         — raw serial receive
    serial_tx.bin         — raw serial transmit
    radar_context.jsonl   — RadarContext timeline
    jam_code.jsonl        — JamCode timeline
    receiver.log          — receiver output
    radar.log             — radar slice output
    referee_simulator.log — driver output
    assertions.json       — PASS/FAIL authority
    artifact_sha256.json  — hash manifest
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .assertions import run_all_assertions, assertions_pass


@dataclass
class FileHashCache:
    """Cached file hash by path, size, and mtime.

    Avoids re-hashing large files when they haven't changed. The cache
    stores (path, size, mtime) → sha256 entries so subsequent runs can
    skip re-computation of large artifacts like serial_rx.bin.
    """

    entries: Dict[str, str] = field(default_factory=dict)

    def get(self, path: Path) -> Optional[str]:
        """Return cached hash if file size and mtime haven't changed."""
        try:
            stat = path.stat()
        except OSError:
            return None
        cache_key = f"{path}:{stat.st_size}:{stat.st_mtime_ns}"
        return self.entries.get(cache_key)

    def set(self, path: Path, sha256: str) -> None:
        """Cache a hash entry."""
        try:
            stat = path.stat()
        except OSError:
            return
        cache_key = f"{path}:{stat.st_size}:{stat.st_mtime_ns}"
        self.entries[cache_key] = sha256

    def clear(self) -> None:
        """Clear all cache entries."""
        self.entries.clear()


# Default global cache — shared across runs
_global_file_hash_cache = FileHashCache()


class EvidenceBundle:
    """Immutable evidence directory for one closed-loop run.

    Usage::

        bundle = EvidenceBundle(run_dir)
        bundle.collect_scenario(scenario_path)
        bundle.collect_processes(orchestrator)
        bundle.collect_assertions(context_trace)
        ok = bundle.finalize()
    """

    REQUIRED_ARTIFACTS = [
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
    ]

    def __init__(self, run_dir: Path) -> None:
        self.run_dir = run_dir
        self._context_trace: List[Dict[str, Any]] = []
        self._jam_code_trace: List[Dict[str, Any]] = []
        self._assertion_results: List[Dict[str, Any]] = []
        self._finalized = False

    # ── Collection methods ─────────────────────────────────────────────

    def write_run_metadata(self, metadata: Dict[str, Any]) -> None:
        """Write run.json metadata."""
        if self._finalized:
            raise RuntimeError(f"Cannot modify evidence after finalize(): {self.run_dir}")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        _write_json(self.run_dir / "run.json", metadata)

    def collect_scenario(self, scenario_path: Path) -> None:
        """Copy the scenario YAML into the evidence directory."""
        if self._finalized:
            raise RuntimeError(f"Cannot modify evidence after finalize(): {self.run_dir}")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        dest = self.run_dir / "scenario.yaml"
        dest.write_bytes(scenario_path.read_bytes())

    def collect_doctor(self, doctor_path: Path) -> None:
        """Copy the doctor.json into the evidence directory."""
        if self._finalized:
            raise RuntimeError(f"Cannot modify evidence after finalize(): {self.run_dir}")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        dest = self.run_dir / "doctor.json"
        dest.write_bytes(doctor_path.read_bytes())

    def collect_processes(self, summary: Dict[str, Any]) -> None:
        """Write processes.json from the orchestrator summary."""
        if self._finalized:
            raise RuntimeError(f"Cannot modify evidence after finalize(): {self.run_dir}")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        _write_json(self.run_dir / "processes.json", summary)

    def collect_ros_topics(self, topics: Dict[str, Any]) -> None:
        """Write ros_topics.json with topic records."""
        if self._finalized:
            raise RuntimeError(f"Cannot modify evidence after finalize(): {self.run_dir}")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        _write_json(self.run_dir / "ros_topics.json", topics)

    def collect_serial_buffers(
        self, rx_bytes: bytes, tx_bytes: bytes
    ) -> None:
        """Write serial_rx.bin and serial_tx.bin."""
        if self._finalized:
            raise RuntimeError(f"Cannot modify evidence after finalize(): {self.run_dir}")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir / "serial_rx.bin").write_bytes(rx_bytes)
        (self.run_dir / "serial_tx.bin").write_bytes(tx_bytes)

    def collect_context_trace(
        self, trace: List[Dict[str, Any]]
    ) -> None:
        """Write radar_context.jsonl from context trace dicts."""
        if self._finalized:
            raise RuntimeError(f"Cannot modify evidence after finalize(): {self.run_dir}")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._context_trace = trace
        with (self.run_dir / "radar_context.jsonl").open("w", encoding="utf-8") as f:
            for entry in trace:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def collect_jam_code_trace(
        self, trace: List[Dict[str, Any]]
    ) -> None:
        """Write jam_code.jsonl from jam code trace dicts."""
        if self._finalized:
            raise RuntimeError(f"Cannot modify evidence after finalize(): {self.run_dir}")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._jam_code_trace = trace
        with (self.run_dir / "jam_code.jsonl").open("w", encoding="utf-8") as f:
            for entry in trace:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def collect_assertions(
        self,
        context_trace: List[Dict[str, Any]],
        expected_key_count: int | None = None,
        expected_levels: List[int] | None = None,
    ) -> List[Dict[str, Any]]:
        """Run all assertions and save assertions.json."""
        if self._finalized:
            raise RuntimeError(f"Cannot modify evidence after finalize(): {self.run_dir}")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._assertion_results = run_all_assertions(
            context_trace,
            expected_key_count=expected_key_count,
            expected_levels=expected_levels,
        )
        _write_json(self.run_dir / "assertions.json", {
            "results": self._assertion_results,
            "pass": assertions_pass(self._assertion_results),
            "timestamp": time.time(),
        })
        return self._assertion_results

    def collect_from_pty(self, pty_transport: Any) -> None:
        """Collect serial evidence from a PtyTransport instance."""
        if self._finalized:
            raise RuntimeError(f"Cannot modify evidence after finalize(): {self.run_dir}")
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir / "serial_rx.bin").write_bytes(
            bytes(pty_transport.rx_buffer)
        )
        (self.run_dir / "serial_tx.bin").write_bytes(
            bytes(pty_transport.tx_buffer)
        )

    # ── Finalization ────────────────────────────────────────────────────

    def is_complete(self) -> bool:
        """Check that all required artifacts are present and non-empty.

        Returns:
            True if every required artifact file exists and has non-zero size.
            artifact_sha256.json is excluded because it is generated by
            finalize() itself; checking for it would create a circular
            dependency.
        """
        for artifact in self.REQUIRED_ARTIFACTS:
            if artifact == "artifact_sha256.json":
                continue
            path = self.run_dir / artifact
            if not path.is_file():
                return False
            if path.stat().st_size == 0:
                return False
        return True

    def missing_artifacts(self) -> List[str]:
        """Return names of missing or empty required artifacts."""
        missing: List[str] = []
        for artifact in self.REQUIRED_ARTIFACTS:
            if artifact == "artifact_sha256.json":
                continue
            path = self.run_dir / artifact
            if not path.is_file():
                missing.append(artifact)
            elif path.stat().st_size == 0:
                missing.append(f"{artifact} (empty)")
        return missing

    def finalize(self) -> bool:
        """Verify all required artifacts, compute SHA-256, write manifest.

        Steps:
            1. Check all required artifacts exist and are non-empty
            2. Compute SHA-256 for each artifact (except artifact_sha256.json itself)
            3. Write artifact_sha256.json manifest
            4. Return True if complete, False otherwise

        Note: artifact_sha256.json is NOT included in its own hash calculation
        to avoid a circular dependency.

        Returns:
            True if all artifacts are present and complete.
        """
        if not self.is_complete():
            return False

        manifest: Dict[str, str] = {}
        for artifact in sorted(self.REQUIRED_ARTIFACTS):
            if artifact == "artifact_sha256.json":
                continue  # Skip self — avoid circular hash
            path = self.run_dir / artifact
            sha256 = self._compute_hash(path)
            manifest[artifact] = sha256

        _write_json(self.run_dir / "artifact_sha256.json", {
            "schema_version": 1,
            "artifacts": manifest,
            "timestamp": time.time(),
        })
        self._finalized = True
        return True

    def _compute_hash(self, path: Path) -> str:
        """Compute SHA-256 hash of a file, using cache if available.

        Large files (serial_rx.bin, serial_tx.bin) use the global cache
        keyed by (path, size, mtime) to avoid redundant hashing.
        """
        cached = _global_file_hash_cache.get(path)
        if cached is not None:
            return cached

        sha256 = hashlib.sha256()
        with path.open("rb") as f:
            while True:
                chunk = f.read(65536)  # 64KB chunks
                if not chunk:
                    break
                sha256.update(chunk)
        result = sha256.hexdigest()
        _global_file_hash_cache.set(path, result)
        return result

    # ── Binding ─────────────────────────────────────────────────────────

    def bind_commit_and_scenario_hash(
        self, repo_root: Path, scenario_path: Path
    ) -> Dict[str, str]:
        """Bind evidence to repository commit and scenario hash.

        Returns a dict with repo_commit and scenario_sha256 keys.
        Checks for dirty repo (uncommitted changes) which would prevent
        evidence finalization.

        Args:
            repo_root: Path to the git repository root.
            scenario_path: Path to the scenario YAML file.

        Returns:
            Dict with repo_commit, scenario_sha256, and scenario_path.

        Raises:
            RuntimeError: If the repository has uncommitted changes.
        """
        if self._is_dirty(repo_root):
            raise RuntimeError(
                "Repository has uncommitted changes — evidence finalization refused. "
                "Commit or stash changes before collecting evidence."
            )

        commit = self._get_commit(repo_root)
        scenario_hash = self._compute_hash(scenario_path)

        binding = {
            "repo_commit": commit,
            "scenario_sha256": scenario_hash,
            "scenario_path": str(scenario_path),
        }

        # Update run.json with binding
        run_path = self.run_dir / "run.json"
        if run_path.is_file():
            run_data = json.loads(run_path.read_text(encoding="utf-8"))
            run_data.update(binding)
            _write_json(run_path, run_data)
        else:
            _write_json(run_path, binding)

        return binding

    @staticmethod
    def _is_dirty(repo_root: Path) -> bool:
        """Check if a git repository has uncommitted changes."""
        try:
            result = subprocess.run(
                ["git", "diff", "--quiet", "HEAD"],
                cwd=str(repo_root),
                capture_output=True,
                text=True,
            )
            # exit code 0 = clean, 1 = dirty
            status = subprocess.run(
                ["git", "diff", "--cached", "--quiet", "HEAD"],
                cwd=str(repo_root),
                capture_output=True,
                text=True,
            )
            return result.returncode != 0 or status.returncode != 0
        except (FileNotFoundError, subprocess.SubprocessError):
            return False  # Not a git repo — can't check

    @staticmethod
    def _get_commit(repo_root: Path) -> str:
        """Get the current HEAD commit hash."""
        try:
            result = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=str(repo_root),
                capture_output=True,
                text=True,
                check=True,
            )
            return result.stdout.strip()
        except (FileNotFoundError, subprocess.SubprocessError):
            return "unknown"

    # ── Verification ────────────────────────────────────────────────────

    def verify_hashes(self) -> Tuple[bool, List[str]]:
        """Verify that every SHA-256 in the manifest matches the actual file.

        Returns:
            Tuple of (all_valid, mismatches_list).
        """
        manifest_path = self.run_dir / "artifact_sha256.json"
        if not manifest_path.is_file():
            return False, ["artifact_sha256.json not found"]

        manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        artifacts = manifest_data.get("artifacts", {})
        mismatches: List[str] = []

        for artifact_name, expected_hash in artifacts.items():
            path = self.run_dir / artifact_name
            if not path.is_file():
                mismatches.append(f"{artifact_name}: file missing")
                continue
            actual_hash = self._compute_hash(path)
            if actual_hash != expected_hash:
                mismatches.append(
                    f"{artifact_name}: expected {expected_hash[:12]}..., "
                    f"got {actual_hash[:12]}..."
                )

        return len(mismatches) == 0, mismatches

    # ── Accessors ───────────────────────────────────────────────────────

    @property
    def assertion_results(self) -> List[Dict[str, Any]]:
        """Return the cached assertion results."""
        return self._assertion_results

    @property
    def all_passed(self) -> bool:
        """Return True if all assertions passed."""
        return assertions_pass(self._assertion_results)


# ── Helpers ──────────────────────────────────────────────────────────────


def _write_json(path: Path, data: object) -> None:
    """Write JSON with atomic semantics: write to temp, then rename."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(data, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )
    tmp.replace(path)


def clear_hash_cache() -> None:
    """Clear the global file hash cache."""
    _global_file_hash_cache.clear()

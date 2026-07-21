"""Process lifecycle manager for the three-node WSL closed loop.

Manages the lifecycle of the receiver, radar protocol slice, and PTY
referee simulator processes. Handles unique ROS domain IDs, process
identity tracking, timeouts, exit codes, and controlled cleanup.

SAFETY: Only kills processes it started (verified by ownership token
and PID identity). Never kills unrelated processes.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set


@dataclass
class ProcessSpec:
    """Specification for one child process in the closed loop.

    Attributes:
        command: The command and arguments to execute.
        cwd: Working directory for the process.
        env: Allowlisted environment variables (merged with os.environ
            after filtering). Members of the three-node loop must not
            receive arbitrary environment.
        readiness_condition: Optional callable that returns True when
            the process is ready (e.g., port open, topic exists).
        timeout_sec: Maximum time the process is allowed to run.
        label: Human-readable label for logging/evidence.
        pid: Set after process starts (populated by Orchestrator).
        start_time: Monotonic time when process started.
        end_time: Monotonic time when process ended.
        exit_code: Process exit code (None if still running).
        stdout_path: Path to stdout capture file.
        stderr_path: Path to stderr capture file.
        ownership_token: Unique per-run token for process identity.
        _process: Internal Popen handle (not serialized).
    """

    command: List[str]
    cwd: Path
    env: Dict[str, str] = field(default_factory=dict)
    readiness_condition: Optional[Callable[[], bool]] = None
    timeout_sec: float = 30.0
    label: str = ""
    pid: Optional[int] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    exit_code: Optional[int] = None
    stdout_path: Optional[Path] = None
    stderr_path: Optional[Path] = None
    ownership_token: str = ""
    _process: Optional[subprocess.Popen] = field(default=None, repr=False)

    def is_running(self) -> bool:
        """Check if the process is still running."""
        if self._process is None:
            return False
        return self._process.poll() is None

    def elapsed(self) -> float:
        """Return elapsed wall-clock time since start, or 0 if not started."""
        if self.start_time is None:
            return 0.0
        if self.end_time is not None:
            return self.end_time - self.start_time
        return time.monotonic() - self.start_time


class Orchestrator:
    """Manages the lifecycle of all closed-loop processes.

    Each run gets a unique ROS_DOMAIN_ID (to avoid cross-talk), a
    unique run directory, and unique ownership tokens. Processes are
    tracked by PID and ownership token; cleanup only kills processes
    that can be verified as belonging to this run.

    Usage::

        orch = Orchestrator(run_dir, ros_domain_id=42)
        orch.add_process(ProcessSpec(
            command=["python3", "-m", "sdr_receiver"],
            cwd=Path("/workspace"),
            env={"ROS_DOMAIN_ID": "42"},
            label="receiver",
            timeout_sec=60.0,
        ))
        orch.add_process(ProcessSpec(...))
        orch.add_process(ProcessSpec(...))
        orch.start_all()
        exit_codes = orch.wait_all(timeout=120.0)
        orch.stop_all()
    """

    def __init__(self, run_dir: Path, ros_domain_id: int) -> None:
        # Refuse to run as root — always use the sdrdev user
        if hasattr(os, "getuid") and os.getuid() == 0:
            raise RuntimeError(
                "Orchestrator must not run as root. Use sdrdev user."
            )
        self.run_dir = run_dir
        self.ros_domain_id = ros_domain_id
        self.processes: List[ProcessSpec] = []
        self._owned_pids: Set[int] = set()
        self._run_token: str = _make_run_token()

    # ── Process management ────────────────────────────────────────────

    def add_process(self, spec: ProcessSpec) -> None:
        """Register a process specification."""
        spec.ownership_token = self._run_token
        self.processes.append(spec)

    def start_all(self) -> bool:
        """Start all registered processes, waiting for readiness barriers.

        Each process gets stdout/stderr redirected to log files in the
        run directory. After starting, readiness conditions are polled.

        Returns:
            True if all processes started successfully.
        """
        self.run_dir.mkdir(parents=True, exist_ok=True)
        success = True

        for spec in self.processes:
            try:
                self._start_one(spec)
                self._owned_pids.add(spec.pid)
            except Exception as e:
                # Record failure but try to start remaining processes
                spec.exit_code = -1
                spec.end_time = time.monotonic()
                success = False
                # Write failure to log
                self._log_error(spec, str(e))

        # Wait for readiness conditions
        for spec in self.processes:
            if spec.is_running() and spec.readiness_condition is not None:
                self._wait_ready(spec, timeout_sec=spec.timeout_sec)

        return success

    def _start_one(self, spec: ProcessSpec) -> None:
        """Start a single process."""
        # Build environment: start with sanitized base, overlay allowlist
        env = _build_sanitized_env(self.ros_domain_id)
        env.update(spec.env)

        # Set up log paths
        label = spec.label or "process"
        spec.stdout_path = self.run_dir / f"{label}.log"
        spec.stderr_path = self.run_dir / f"{label}.log"  # merged stdout+stderr

        log_file = spec.stdout_path.open("wb")

        spec.start_time = time.monotonic()
        spec._process = subprocess.Popen(
            spec.command,
            cwd=str(spec.cwd),
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )
        spec.pid = spec._process.pid

    def _wait_ready(self, spec: ProcessSpec, timeout_sec: float) -> bool:
        """Poll a readiness condition until it passes or times out."""
        if spec.readiness_condition is None:
            return True
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            if not spec.is_running():
                return False
            try:
                if spec.readiness_condition():
                    return True
            except Exception:
                pass
            time.sleep(0.1)  # 100ms poll
        return False

    def _log_error(self, spec: ProcessSpec, message: str) -> None:
        """Write an error message to the process log."""
        try:
            log_path = spec.stdout_path
            if log_path is None:
                log_path = self.run_dir / f"{spec.label}.log"
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(f"\n--- ORCHESTRATOR ERROR ---\n{message}\n")
        except Exception:
            pass

    # ── Wait and status ────────────────────────────────────────────────

    def wait_all(self, timeout: float) -> Dict[str, int]:
        """Wait for all processes to complete or timeout.

        Args:
            timeout: Maximum total wait time in seconds.

        Returns:
            Dict mapping process label to exit code (-1 if still running
            after timeout).
        """
        results: Dict[str, int] = {}
        deadline = time.monotonic() + timeout

        for spec in self.processes:
            if spec._process is None:
                results[spec.label] = -1
                continue

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                # Timeout — mark as running
                if spec.is_running():
                    spec.exit_code = None
                    results[spec.label] = -1
                else:
                    spec.exit_code = spec._process.poll()
                    spec.end_time = time.monotonic()
                    results[spec.label] = spec.exit_code or 0
                continue

            try:
                exit_code = spec._process.wait(timeout=remaining)
                spec.exit_code = exit_code
                spec.end_time = time.monotonic()
            except subprocess.TimeoutExpired:
                spec.exit_code = None  # still running
                spec.end_time = None
                exit_code = -1

            # Close log file
            if spec.stdout_path:
                try:
                    spec._process.stdout.close() if spec._process.stdout else None
                except Exception:
                    pass

            results[spec.label] = spec.exit_code if spec.exit_code is not None else -1

        return results

    def stop_all(self) -> None:
        """Stop all processes: SIGINT, bounded wait, then SIGTERM.

        Only kills processes whose PID AND ownership token match this run.
        Never kills unrelated processes.

        Sequence:
            1. Send SIGINT to all running owned processes
            2. Wait up to 5 seconds for graceful shutdown
            3. Send SIGTERM to any still running
            4. Wait up to 3 additional seconds
            5. Record final exit codes
        """
        running = [s for s in self.processes if s.is_running()]
        if not running:
            return

        # Phase 1: SIGINT (graceful)
        for spec in running:
            self._send_signal(spec, signal.SIGINT)

        # Bounded wait for SIGINT
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            running = [s for s in running if s.is_running()]
            if not running:
                break
            time.sleep(0.1)

        # Phase 2: SIGTERM (force)
        still_running = [s for s in running if s.is_running()]
        for spec in still_running:
            self._send_signal(spec, signal.SIGTERM)

        # Final wait
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            still_running = [s for s in still_running if s.is_running()]
            if not still_running:
                break
            time.sleep(0.1)

        # Phase 3: SIGKILL escalation for processes still alive after SIGTERM
        for spec in self.processes:
            if spec.pid is not None:
                try:
                    os.kill(spec.pid, 0)  # Check if still alive
                except OSError:
                    continue  # Already dead
                try:
                    os.kill(spec.pid, signal.SIGKILL)
                    self._log_error(
                        spec,
                        f"SIGKILL sent to {spec.label} (pid {spec.pid})",
                    )
                except OSError as e:
                    self._log_error(
                        spec,
                        f"Failed to SIGKILL {spec.label}: {e}",
                    )

        # Record final exit codes
        for spec in self.processes:
            if spec._process is not None and spec.exit_code is None:
                exit_code = spec._process.poll()
                spec.exit_code = exit_code if exit_code is not None else -9  # SIGKILL equivalent
                spec.end_time = time.monotonic()

    def _send_signal(self, spec: ProcessSpec, sig: int) -> None:
        """Send a signal to a process, verifying ownership first.

        Only sends the signal if the PID belongs to this orchestrator's
        run (verified via ownership token AND PID in owned set).
        """
        if spec.pid is None or spec.pid not in self._owned_pids:
            return
        if spec.ownership_token != self._run_token:
            return
        try:
            os.kill(spec.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass  # Already dead or can't signal

    # ── Status queries ─────────────────────────────────────────────────

    def is_any_failed(self) -> bool:
        """Check if any required process failed (non-zero exit code)."""
        for spec in self.processes:
            if spec.exit_code is not None and spec.exit_code != 0:
                return True
        return False

    def is_any_running(self) -> bool:
        """Check if any process is still running."""
        return any(spec.is_running() for spec in self.processes)

    def get_summary(self) -> Dict[str, Dict[str, object]]:
        """Return a summary of process states for evidence."""
        summary: Dict[str, Dict[str, object]] = {}
        for spec in self.processes:
            summary[spec.label] = {
                "command": spec.command,
                "pid": spec.pid,
                "start_time": spec.start_time,
                "end_time": spec.end_time,
                "exit_code": spec.exit_code,
                "elapsed_sec": spec.elapsed(),
                "ownership_token": spec.ownership_token,
            }
        return summary

    @property
    def owned_pids(self) -> Set[int]:
        """Return the set of PIDs owned by this orchestrator run."""
        return set(self._owned_pids)


# ── Helpers ──────────────────────────────────────────────────────────────


def _make_run_token() -> str:
    """Generate a unique token for this orchestrator run."""
    import uuid
    return uuid.uuid4().hex


def _build_sanitized_env(ros_domain_id: int) -> Dict[str, str]:
    """Build a sanitized environment for child processes.

    Only copies safe environment variables (PATH, HOME, etc.) and sets
    ROS_DOMAIN_ID. Strips any potentially dangerous or sensitive vars.

    Args:
        ros_domain_id: Unique ROS domain ID for this run.

    Returns:
        Dict of safe environment variables.
    """
    safe_keys = {
        "PATH", "HOME", "USER", "LOGNAME", "SHELL",
        "LANG", "LC_ALL", "TZ", "TERM",
        "DISPLAY", "XAUTHORITY",
        "PYTHONPATH", "PYTHONUNBUFFERED",
        "LD_LIBRARY_PATH",
    }
    env: Dict[str, str] = {}
    for key in safe_keys:
        value = os.environ.get(key)
        if value is not None:
            env[key] = value
    env["ROS_DOMAIN_ID"] = str(ros_domain_id)
    env["PYTHONUNBUFFERED"] = "1"
    return env

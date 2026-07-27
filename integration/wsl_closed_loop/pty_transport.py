"""Owned PTY lifecycle for one referee scenario run.

Provides a PtyTransport that manages a Linux PTY master/slave pair,
buffers all transmitted and received A5 frames, and saves evidence.

SAFETY: NEVER removes /dev/pts/* paths — only closes FDs it opened.
"""

from __future__ import annotations

import os
import time as _time
from pathlib import Path


class PtyTransport:
    """Owned PTY lifecycle for one referee scenario run.

    Opens a PTY pair, keeps the master FD for read/write, records the
    slave path for external connection, and logs every byte in rx_buffer
    and tx_buffer.

    Attributes:
        master_fd: File descriptor for the PTY master side.
        slave_path: Device path of the PTY slave (e.g. /dev/pts/3).
        pid: Process ID at open() time for identity tracking.
        start_identity: Human-readable identity string.
        rx_buffer: Every byte ever read from the PTY master.
        tx_buffer: Every byte ever written to the PTY master.
    """

    def __init__(self, master_fd: int = -1, slave_path: str = "") -> None:
        self.master_fd: int = master_fd
        self.slave_path: str = slave_path
        self.pid: int = 0
        self.start_identity: str = ""
        self.rx_buffer: bytearray = bytearray()
        self.tx_buffer: bytearray = bytearray()

    # ── Lifecycle ──────────────────────────────────────────────────────

    def open(self) -> str:
        """Open a PTY pair. Return the slave device path.

        The slave FD is closed immediately after recording its path —
        the caller is responsible for opening the slave path separately
        if bidirectional testing is needed.
        """
        self.master_fd, slave_fd = os.openpty()
        self.slave_path = os.ttyname(slave_fd)
        os.close(slave_fd)
        self.pid = os.getpid()
        self.start_identity = f"pid={self.pid}"
        self._setup_nonblocking()
        return self.slave_path

    def _setup_nonblocking(self) -> None:
        """Set the master FD to non-blocking mode."""
        import fcntl

        flags = fcntl.fcntl(self.master_fd, fcntl.F_GETFL)
        fcntl.fcntl(self.master_fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)

    def close(self) -> None:
        """Close the master FD. NEVER remove /dev/pts/* paths."""
        if self.master_fd >= 0:
            os.close(self.master_fd)
            self.master_fd = -1

    # ── I/O ────────────────────────────────────────────────────────────

    def write_frame(self, frame_bytes: bytes) -> int:
        """Write an A5 frame to the PTY master. Record in tx_buffer.

        Args:
            frame_bytes: Complete A5 frame to transmit.

        Returns:
            Number of bytes actually written.
        """
        written = os.write(self.master_fd, frame_bytes)
        self.tx_buffer.extend(frame_bytes[:written])
        return written

    def read_available(self, timeout_ms: int = 100) -> bytes:
        """Read available bytes from the PTY master. Append to rx_buffer.

        Uses non-blocking os.read() with a short poll loop — NOT select(),
        which can silently fail to wake up on PTY file descriptors due to
        line-discipline buffering.

        Treats an empty read (b'') as a transient PTY quirk — the line
        discipline may return empty bytes instead of EAGAIN — and keeps
        polling until the timeout expires or real data arrives.

        Args:
            timeout_ms: Maximum time to wait for data (milliseconds).

        Returns:
            Bytes read, or empty bytes if nothing available within timeout.
        """
        deadline = _time.monotonic() + timeout_ms / 1000.0
        empty_streak = 0
        while True:
            try:
                data = os.read(self.master_fd, 4096)
            except BlockingIOError:
                if _time.monotonic() >= deadline:
                    return b""
                _time.sleep(0.001)  # 1 ms poll — low overhead, high responsiveness
                empty_streak = 0
                continue
            if data:
                self.rx_buffer.extend(data)
                return data
            # Empty read — spurious on PTY, NOT real EOF unless persistent
            empty_streak += 1
            if empty_streak > 10:  # 10 consecutive empty reads ≈ EOF
                return b""
            if _time.monotonic() >= deadline:
                return b""
            _time.sleep(0.001)

    # ── Evidence ───────────────────────────────────────────────────────

    def save_evidence(self, dir_path: Path) -> None:
        """Save serial_rx.bin and serial_tx.bin to an evidence directory.

        Creates the directory if it does not exist.

        Args:
            dir_path: Target directory for serial_rx.bin and serial_tx.bin.
        """
        dir_path.mkdir(parents=True, exist_ok=True)
        (dir_path / "serial_rx.bin").write_bytes(bytes(self.rx_buffer))
        (dir_path / "serial_tx.bin").write_bytes(bytes(self.tx_buffer))

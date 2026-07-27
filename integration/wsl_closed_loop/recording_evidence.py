"""Recording evidence classification and contract validation (L3).

Defines the contract for L3 official recording evidence:

- Confirmed oracle:   strong key assertions with official conclusions
- Candidate:          diagnostic-only, never promoted to confirmed
- Context-negative:   allows physical decode but enforces zero JamCode
- Fault:              must have safe_failure_reason

Each classification has specific validation rules that must be
satisfied before a recording can enter the evidence pipeline.

Path conversion: E:\\录波\\raw_data.bin → /mnt/e/录波/raw_data.bin
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional


# ── Classification constants ───────────────────────────────────────────────

CONFIRMED_ORACLE = "confirmed_oracle"
CANDIDATE = "candidate"
CONTEXT_NEGATIVE = "context_negative"
FAULT = "fault"

VALID_CLASSIFICATIONS = {CONFIRMED_ORACLE, CANDIDATE, CONTEXT_NEGATIVE, FAULT}


# ── Data types ─────────────────────────────────────────────────────────────


@dataclass
class RecordingManifestEntry:
    """One entry in an L3 recording manifest.

    Fields:
        identity:           Unique stable path/identifier for the recording file.
                            May use Windows paths (E:\\录波\\...) which get
                            converted to WSL paths (/mnt/e/录波/...).
        size:               File size in bytes (for hash cache verification).
        mtime:              Last modification time (for hash cache verification).
        sha256:             Expected SHA-256 hash of the recording file.
        classification:     One of CONFIRMED_ORACLE, CANDIDATE,
                            CONTEXT_NEGATIVE, FAULT.
        synthetic_key:      Synthetic protocol key (required for confirmed_oracle
                            and context_negative).
        official_conclusion:Official oracle conclusion (required for
                            confirmed_oracle).
        safe_failure_reason:Reason the recording failed safely (required for
                            fault).
    """

    identity: str
    size: int
    mtime: str
    sha256: str
    classification: str
    synthetic_key: Optional[str] = None
    official_conclusion: Optional[str] = None
    safe_failure_reason: Optional[str] = None
    expected_jamcodes: Optional[List[str]] = None


# ── Validation (assertions.py-compatible) ─────────────────────────────────


def validate_evidence_contract(entry: RecordingManifestEntry) -> Dict[str, Any]:
    """Validate a manifest entry against the evidence contract.

    Returns an assertion-style dict matching assertions.py:
        pass, assertion, detail.

    Validation rules per classification are documented in the module docstring.
    """
    assertion_name = "validate_evidence_contract"

    # --- 1. Must be a valid classification ---
    if entry.classification not in VALID_CLASSIFICATIONS:
        return {
            "pass": False,
            "assertion": assertion_name,
            "detail": (
                f"Invalid classification '{entry.classification}' for "
                f"recording '{entry.identity}'. Must be one of: "
                f"{', '.join(sorted(VALID_CLASSIFICATIONS))}."
            ),
        }

    # --- 2. Confirmed oracle ---
    if entry.classification == CONFIRMED_ORACLE:
        missing = []
        if not entry.synthetic_key:
            missing.append("synthetic_key")
        if not entry.official_conclusion:
            missing.append("official_conclusion")
        if missing:
            return {
                "pass": False,
                "assertion": assertion_name,
                "detail": (
                    f"Confirmed oracle recording '{entry.identity}' is missing "
                    f"required fields: {', '.join(missing)}."
                ),
            }
        # Strong assertion: if expected_jamcodes is provided,
        # synthetic_key must match one of them.
        if entry.expected_jamcodes is not None:
            if entry.synthetic_key not in entry.expected_jamcodes:
                return {
                    "pass": False,
                    "assertion": assertion_name,
                    "detail": (
                        f"Confirmed oracle recording '{entry.identity}' "
                        f"synthetic_key '{entry.synthetic_key}' does not match "
                        f"expected jamcodes {entry.expected_jamcodes}."
                    ),
                }
        return {
            "pass": True,
            "assertion": assertion_name,
            "detail": (
                f"Confirmed oracle recording '{entry.identity}' has "
                f"synthetic_key and official_conclusion."
            ),
        }

    # --- 3. Candidate ---
    if entry.classification == CANDIDATE:
        return {
            "pass": True,
            "assertion": assertion_name,
            "detail": (
                f"Candidate recording '{entry.identity}' is diagnostic-only. "
                f"It will not be promoted to confirmed."
            ),
        }

    # --- 4. Context-negative ---
    if entry.classification == CONTEXT_NEGATIVE:
        if not entry.synthetic_key:
            return {
                "pass": False,
                "assertion": assertion_name,
                "detail": (
                    f"Context-negative recording '{entry.identity}' must have "
                    f"synthetic_key for physical decode, even though JamCode "
                    f"output must be zero."
                ),
            }
        return {
            "pass": True,
            "assertion": assertion_name,
            "detail": (
                f"Context-negative recording '{entry.identity}' allows physical "
                f"decode with synthetic_key but enforces zero JamCode output."
            ),
        }

    # --- 5. Fault ---
    if entry.classification == FAULT:
        if not entry.safe_failure_reason:
            return {
                "pass": False,
                "assertion": assertion_name,
                "detail": (
                    f"Fault recording '{entry.identity}' must have a "
                    f"safe_failure_reason to document why it failed safely."
                ),
            }
        return {
            "pass": True,
            "assertion": assertion_name,
            "detail": (
                f"Fault recording '{entry.identity}' has safe_failure_reason: "
                f"'{entry.safe_failure_reason}'."
            ),
        }

    # Unreachable
    return {
        "pass": False,
        "assertion": assertion_name,
        "detail": f"Unhandled classification '{entry.classification}'.",
    }


# ── Manifest loading ──────────────────────────────────────────────────────


def load_manifest(path: Path) -> List[RecordingManifestEntry]:
    """Load and parse an L3 recording manifest JSON file.

    Expected format:
        {"recordings": [{"identity": ..., "size": ..., "sha256": ...,
                         "classification": ..., ...}]}

    Or a top-level array of entries.

    Args:
        path: Path to the manifest JSON file.

    Returns:
        List of RecordingManifestEntry objects.

    Raises:
        FileNotFoundError: If the manifest file does not exist.
        ValueError: If the manifest is malformed or contains invalid entries.
    """
    if not path.is_file():
        raise FileNotFoundError(f"Recording manifest not found: {path}")

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON in manifest '{path}': {e}")

    entries_raw: list[dict[str, Any]] = []
    if isinstance(raw, dict):
        entries_raw = raw.get("recordings", [])
    elif isinstance(raw, list):
        entries_raw = raw
    else:
        raise ValueError(
            f"Manifest '{path}' must contain a 'recordings' array or be "
            f"a top-level array of entries."
        )

    if not isinstance(entries_raw, list):
        raise ValueError(
            f"Manifest '{path}': 'recordings' is not an array."
        )

    entries: List[RecordingManifestEntry] = []
    for i, entry_raw in enumerate(entries_raw):
        if not isinstance(entry_raw, dict):
            raise ValueError(f"Entry at index {i} is not a dict.")

        identity = (entry_raw.get("identity") or "").strip()
        if not identity:
            raise ValueError(f"Entry at index {i} is missing 'identity'.")

        classification = (entry_raw.get("classification") or "").strip()
        if classification not in VALID_CLASSIFICATIONS:
            raise ValueError(
                f"Entry '{identity}' has invalid classification "
                f"'{classification}'. Must be one of: "
                f"{', '.join(sorted(VALID_CLASSIFICATIONS))}."
            )

        entry = RecordingManifestEntry(
            identity=identity,
            size=int(entry_raw.get("size", 0)),
            mtime=str(entry_raw.get("mtime", "")),
            sha256=str(entry_raw.get("sha256", "")),
            classification=classification,
            synthetic_key=entry_raw.get("synthetic_key"),
            official_conclusion=entry_raw.get("official_conclusion"),
            safe_failure_reason=entry_raw.get("safe_failure_reason"),
        )
        entries.append(entry)

    return entries


# ── Hash verification ─────────────────────────────────────────────────────


def compute_file_hash(path: Path) -> str:
    """Compute SHA-256 hash of a file.

    Args:
        path: Path to the file.

    Returns:
        Hex SHA-256 digest string (uppercase).

    Raises:
        FileNotFoundError: If the file does not exist.
    """
    if not path.is_file():
        raise FileNotFoundError(f"File not found for hashing: {path}")

    sha256 = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            sha256.update(chunk)
    return sha256.hexdigest().upper()


def verify_entry_hash(
    entry: RecordingManifestEntry, file_path: Path
) -> Dict[str, Any]:
    """Verify that a file's SHA-256 matches the manifest entry.

    This is the gate before any evidence processing: if the hash does
    not match, the file has been tampered with or misidentified.

    Args:
        entry: The manifest entry with expected SHA-256.
        file_path: Resolved path to the actual recording file.

    Returns:
        Assertion-style result dict with pass/assertion/detail keys.
    """
    assertion_name = "verify_entry_hash"

    if not file_path.is_file():
        return {
            "pass": False,
            "assertion": assertion_name,
            "detail": (
                f"Recording file not found: '{file_path}' "
                f"(from identity '{entry.identity}')."
            ),
        }

    actual_hash = compute_file_hash(file_path)
    expected = entry.sha256.upper()

    if actual_hash != expected:
        return {
            "pass": False,
            "assertion": assertion_name,
            "detail": (
                f"Hash mismatch for '{entry.identity}': "
                f"expected {expected[:16]}..., "
                f"got {actual_hash[:16]}... "
                f"(file may have been renamed or tampered)."
            ),
        }
    return {
        "pass": True,
        "assertion": assertion_name,
        "detail": (
            f"Hash verified for '{entry.identity}': "
            f"{expected[:16]}..."
        ),
    }


# ── Path resolution (Windows → WSL) ──────────────────────────────────────


def resolve_recording_path(
    identity: str, search_roots: Optional[List[Path]] = None
) -> Path:
    """Resolve a recording identity to an actual file path.

    Handles Windows-to-WSL path conversion:
        E:\\录波\\... → /mnt/e/录波/...

    Args:
        identity: The identity path from the manifest (may be Windows-style).
        search_roots: Optional list of root directories to search in.

    Returns:
        Resolved Path object.

    Raises:
        FileNotFoundError: If the file cannot be found at any location.
    """
    # Convert Windows paths to WSL paths
    path = Path(_convert_windows_to_wsl(identity))

    if path.is_file():
        return path

    if search_roots:
        for root in search_roots:
            candidate = root / identity
            if candidate.is_file():
                return candidate.resolve()

    raise FileNotFoundError(
        f"Recording file not found: '{identity}'. "
        f"Tried WSL path '{path}' and "
        f"{len(search_roots) if search_roots else 0} search roots."
    )


def _convert_windows_to_wsl(path_str: str) -> str:
    """Convert a Windows path to a WSL path.

    E:\\录波\\raw_data.bin → /mnt/e/录波/raw_data.bin
    """
    if len(path_str) >= 2 and path_str[1] == ":":
        drive = path_str[0].lower()
        rest = path_str[2:].replace("\\", "/")
        return f"/mnt/{drive}{rest}"
    return path_str.replace("\\", "/")


# ── Hash cache (mirrors evidence.py's FileHashCache) ─────────────────────


class RecordingHashCache:
    """Cache file hashes by identity (path, size, mtime).

    Avoids re-hashing large recording files across runs.
    Mirrors evidence.py's FileHashCache pattern.
    """

    def __init__(self) -> None:
        self._entries: Dict[str, str] = {}

    def get(self, identity: str, size: int, mtime: str) -> Optional[str]:
        """Return cached SHA-256 if identity, size, and mtime match."""
        cache_key = f"{identity}:{size}:{mtime}"
        return self._entries.get(cache_key)

    def set(self, identity: str, size: int, mtime: str, sha256: str) -> None:
        """Store a hash cache entry."""
        cache_key = f"{identity}:{size}:{mtime}"
        self._entries[cache_key] = sha256

    def clear(self) -> None:
        """Clear all cached entries."""
        self._entries.clear()

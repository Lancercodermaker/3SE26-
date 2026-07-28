import json
import math
from dataclasses import dataclass
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from rf_transmitter.official_iq import verify_waveform_source
from rf_transmitter.models import Waveform


@dataclass(frozen=True)
class EvidenceResult:
    run_dir: Path
    assertions_path: Path
    passed: bool = True


def _json_safe(value: Any, *, label: str) -> Any:
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError(f"{label} must be JSON-safe")
        return value
    if isinstance(value, Mapping):
        normalized: dict[str, Any] = {}
        for key, nested in value.items():
            if type(key) is not str:
                raise TypeError(f"{label} keys must be strings")
            normalized[key] = _json_safe(nested, label=label)
        return normalized
    if isinstance(value, (list, tuple)):
        return [_json_safe(nested, label=label) for nested in value]
    raise TypeError(f"{label} must be JSON-safe")


def _allocate_run_dir(root: Path) -> Path:
    run_number = 1
    while True:
        run_dir = root / f"run-{run_number:04d}"
        try:
            run_dir.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            run_number += 1
            continue
        return run_dir


def finalize_failure_evidence(
    root: Path,
    *,
    waveform: object | None,
    profile: object,
    assertion_name: object,
    safe_failure_reason: str,
    verification_error: BaseException | None = None,
) -> EvidenceResult:
    """Persist a failure without claiming that an unverified source is valid."""
    if not isinstance(safe_failure_reason, str) or not safe_failure_reason.strip():
        raise ValueError("safe_failure_reason must be a nonempty string")
    normalized_profile = _json_safe(profile, label="profile") if isinstance(profile, Mapping) else {}
    normalized_name = assertion_name.strip() if isinstance(assertion_name, str) and assertion_name.strip() else "run_failed"
    run_dir = _allocate_run_dir(root)
    identity = {
        "source_kind": None,
        "input_sha256": None,
        "samples_sha256": None,
    }
    assertion = {
        "name": normalized_name,
        "passed": False,
        **identity,
        "safe_failure_reason": safe_failure_reason,
    }
    payload = {
        **identity,
        "profile": normalized_profile,
        "provenance": {"source_verification": "unverified"},
        "source_verification": "unverified",
        "assertions": [assertion],
        "safe_failure_reason": safe_failure_reason,
    }
    if verification_error is not None:
        payload["verification_error_type"] = type(verification_error).__name__
    assertions = run_dir / "assertions.json"
    assertions.write_text(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False), encoding="utf-8")
    return EvidenceResult(run_dir, assertions, False)


def finalize_evidence(root: Path, *, waveform: Waveform, profile: Mapping[str, Any], assertion_name: str, passed: bool, safe_failure_reason: str | None = None) -> EvidenceResult:
    if not isinstance(passed, bool):
        raise TypeError("passed must be boolean")
    if not isinstance(waveform, Waveform):
        raise TypeError("waveform must be a Waveform")
    if not isinstance(assertion_name, str) or not assertion_name.strip():
        raise ValueError("assertion_name must be a nonempty string")
    if not isinstance(profile, Mapping):
        raise TypeError("profile must be a JSON-safe mapping")
    normalized_profile = _json_safe(profile, label="profile")
    if safe_failure_reason is not None and (not isinstance(safe_failure_reason, str) or not safe_failure_reason.strip()):
        raise ValueError("safe_failure_reason must be a nonempty string")
    if not passed and safe_failure_reason is None:
        raise ValueError("safe_failure_reason is required for a failed assertion")
    identity = {**verify_waveform_source(waveform), "samples_sha256": waveform.samples_sha256}
    run_dir = _allocate_run_dir(root)
    payload = {
        "source_kind": identity["source_kind"],
        "input_sha256": identity["input_sha256"],
        "samples_sha256": identity["samples_sha256"],
        "profile": normalized_profile,
        "provenance": dict(waveform.provenance),
        "assertions": [{"name": assertion_name, "passed": passed, **identity}],
        "safe_failure_reason": safe_failure_reason,
    }
    assertions = run_dir / "assertions.json"
    assertions.write_text(json.dumps(payload, indent=2, sort_keys=True, allow_nan=False), encoding="utf-8")
    return EvidenceResult(run_dir, assertions, passed)

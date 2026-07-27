import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class EvidenceResult:
    run_dir: Path
    assertions_path: Path


def finalize_evidence(root: Path, *, source_kind: str, profile: dict, provenance: dict, assertion_name: str, passed: bool, safe_failure_reason: str | None = None) -> EvidenceResult:
    run_dir = root / "run-0001"
    run_dir.mkdir(parents=True, exist_ok=False)
    payload = {
        "source_kind": source_kind,
        "profile": profile,
        "provenance": provenance,
        "assertions": [{"name": assertion_name, "passed": passed}],
        "safe_failure_reason": safe_failure_reason,
    }
    assertions = run_dir / "assertions.json"
    assertions.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return EvidenceResult(run_dir, assertions)

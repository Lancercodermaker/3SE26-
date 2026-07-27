import json
from pathlib import Path

from rf_transmitter.evidence import finalize_evidence


def test_evidence_records_one_boolean_result_per_assertion(tmp_path: Path) -> None:
    result = finalize_evidence(tmp_path, source_kind="synthetic_vector", profile={}, provenance={}, assertion_name="vector_generated", passed=True)
    payload = json.loads(result.assertions_path.read_text(encoding="utf-8"))
    assert payload["assertions"] == [{"name": "vector_generated", "passed": True}]


def test_fault_evidence_records_safe_failure_reason(tmp_path: Path) -> None:
    result = finalize_evidence(tmp_path, source_kind="official_iq", profile={}, provenance={}, assertion_name="hash_verified", passed=False, safe_failure_reason="sha256_mismatch")
    payload = json.loads(result.assertions_path.read_text(encoding="utf-8"))
    assert payload["safe_failure_reason"] == "sha256_mismatch"

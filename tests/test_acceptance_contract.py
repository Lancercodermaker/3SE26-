import json
from pathlib import Path


def test_t2_template_requires_source_profile_and_expectation() -> None:
    template = json.loads(Path("fixtures/manifests/t2_controlled_loopback.template.json").read_text(encoding="utf-8"))
    assert set(template) == {"input", "tx_profile", "safety", "expectation"}
    assert template["safety"]["controlled_environment"] is True
    assert template["safety"]["arm_required"] is True


def test_generated_artifact_paths_remain_ignored() -> None:
    ignore = Path(".gitignore").read_text(encoding="utf-8")
    for path in ("recordings/", "generated_iq/", "evidence/"):
        assert path in ignore


def test_repository_eol_policy_keeps_text_lf_and_rf_artifacts_binary() -> None:
    attributes = Path(".gitattributes").read_text(encoding="utf-8")

    assert "* text=auto eol=lf" in attributes
    for pattern in ("*.c64", "recordings/**", "evidence/**", "generated_iq/**"):
        assert f"{pattern} binary" in attributes


def test_operator_runbook_documents_offline_cli_and_failure_evidence_contract() -> None:
    runbook = Path("docs/l4_rf_operator_zh.md").read_text(encoding="utf-8").lower()

    assert "python -m rf_transmitter.cli" in runbook
    assert "official_iq" in runbook
    assert "manifest" in runbook and "sha-256" in runbook
    assert "synthetic" in runbook and "synthetic_vector" in runbook
    assert "fixture loader" in runbook
    assert "不能改标为" in runbook
    assert "assertions.json" in runbook
    assert "唯一 pass/fail 机器证据" in runbook
    assert "device error" in runbook
    assert "stop error" in runbook
    assert "oracle_not_evaluated" in runbook
    assert "source_verification" in runbook
    assert "fail" in runbook and "非零退出" in runbook
    assert "--transmit" in runbook
    assert "arm-token" in runbook

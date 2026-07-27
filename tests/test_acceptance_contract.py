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

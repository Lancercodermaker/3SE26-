import hashlib
import json
from pathlib import Path

from rf_transmitter.models import OfficialIqInput


class ManifestError(ValueError):
    pass


def load_official_iq_manifest(path: Path) -> OfficialIqInput:
    data = json.loads(path.read_text(encoding="utf-8"))
    required = {
        "id",
        "source_kind",
        "path",
        "sha256",
        "sample_rate_hz",
        "center_frequency_hz",
        "classification",
        "expected",
    }
    if set(data) != required or data["source_kind"] != "official_iq":
        raise ManifestError("invalid official_iq manifest schema")
    recording = Path(data["path"])
    actual = hashlib.sha256(recording.read_bytes()).hexdigest()
    if actual != data["sha256"]:
        raise ManifestError("sha256 mismatch")
    expected = data["expected"]
    return OfficialIqInput(
        data["id"],
        "official_iq",
        recording,
        actual,
        data["sample_rate_hz"],
        data["center_frequency_hz"],
        data["classification"],
        expected.get("jam_code"),
        expected.get("safe_failure_reason"),
    )

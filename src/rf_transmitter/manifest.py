import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from rf_transmitter.models import OfficialIqInput


class ManifestError(ValueError):
    pass


_REQUIRED_FIELDS = {
    "id",
    "source_kind",
    "path",
    "sha256",
    "sample_rate_hz",
    "center_frequency_hz",
    "classification",
    "expected",
}
_CLASSIFICATIONS = {"confirmed_oracle", "candidate", "context_negative", "fault"}
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


@dataclass(frozen=True, slots=True)
class _OfficialIqManifestMetadata:
    id: str
    source_kind: str
    path: Path
    sha256: str
    sample_rate_hz: int
    center_frequency_hz: int
    classification: str
    expected_jam_code: str | None
    expected_safe_failure_reason: str | None
    manifest_path: Path

    def as_input_fields(self, *, sha256: str | None = None) -> tuple[object, ...]:
        return (
            self.id,
            self.source_kind,
            self.path,
            self.sha256 if sha256 is None else sha256,
            self.sample_rate_hz,
            self.center_frequency_hz,
            self.classification,
            self.expected_jam_code,
            self.expected_safe_failure_reason,
            self.manifest_path,
        )


def _load_official_iq_manifest_metadata(path: Path) -> _OfficialIqManifestMetadata:
    manifest_path = Path(path).resolve()
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != _REQUIRED_FIELDS:
        raise ManifestError("invalid official_iq manifest schema")
    if not isinstance(data["id"], str) or not data["id"].strip():
        raise ManifestError("invalid official_iq manifest id")
    if data["source_kind"] != "official_iq":
        raise ManifestError("invalid official_iq manifest source_kind")
    if not isinstance(data["path"], str) or not data["path"].strip():
        raise ManifestError("invalid official_iq manifest path")
    if not isinstance(data["sha256"], str) or not _SHA256_RE.fullmatch(data["sha256"]):
        raise ManifestError("invalid official_iq manifest sha256")
    if type(data["sample_rate_hz"]) is not int or data["sample_rate_hz"] <= 0:
        raise ManifestError("invalid official_iq manifest sample_rate_hz")
    if type(data["center_frequency_hz"]) is not int or not 400_000_000 <= data["center_frequency_hz"] <= 500_000_000:
        raise ManifestError("invalid official_iq manifest center_frequency_hz")
    if data["classification"] not in _CLASSIFICATIONS:
        raise ManifestError("invalid official_iq manifest classification")
    expected = data["expected"]
    if not isinstance(expected, dict) or not set(expected).issubset({"jam_code", "safe_failure_reason"}):
        raise ManifestError("invalid official_iq manifest expected")
    for key, value in expected.items():
        if not isinstance(value, str):
            raise ManifestError(f"invalid official_iq manifest expected {key}")
    jam_code = expected.get("jam_code")
    safe_failure_reason = expected.get("safe_failure_reason")
    if data["classification"] == "confirmed_oracle":
        if set(expected) != {"jam_code"} or not isinstance(jam_code, str) or not jam_code.strip():
            raise ManifestError("invalid classification expectations")
    elif data["classification"] == "fault":
        if set(expected) != {"safe_failure_reason"} or not isinstance(safe_failure_reason, str) or not safe_failure_reason.strip():
            raise ManifestError("invalid classification expectations")
    elif expected:
        raise ManifestError("invalid classification expectations")
    recording = Path(data["path"])
    if not recording.is_absolute():
        recording = manifest_path.parent / recording
    recording = recording.resolve()
    return _OfficialIqManifestMetadata(
        data["id"],
        "official_iq",
        recording,
        data["sha256"].lower(),
        data["sample_rate_hz"],
        data["center_frequency_hz"],
        data["classification"],
        jam_code,
        safe_failure_reason,
        manifest_path,
    )


def _load_official_iq_manifest(path: Path) -> OfficialIqInput:
    metadata = _load_official_iq_manifest_metadata(path)
    actual = hashlib.sha256(metadata.path.read_bytes()).hexdigest()
    if actual != metadata.sha256:
        raise ManifestError("sha256 mismatch")
    return OfficialIqInput(*metadata.as_input_fields(sha256=actual))


def load_official_iq_manifest(path: Path) -> OfficialIqInput:
    try:
        return _load_official_iq_manifest(path)
    except ManifestError:
        raise
    except (OSError, TypeError, ValueError, UnicodeError, KeyError, AttributeError, RuntimeError, RecursionError) as exc:
        raise ManifestError("invalid official_iq manifest") from exc

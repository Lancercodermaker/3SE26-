import hashlib
import math
import re
from collections import namedtuple
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal

import numpy as np


SourceKind = Literal["official_iq", "synthetic_vector"]
Classification = Literal["confirmed_oracle", "candidate", "context_negative", "fault"]
_SOURCE_KINDS = frozenset(("official_iq", "synthetic_vector"))
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_SYNTHETIC_CAPABILITY_TOKEN = object()


class ProvenanceError(ValueError):
    """Raised when a waveform source identity is structurally invalid."""


def _scalar_provenance(provenance: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(provenance, Mapping):
        raise ProvenanceError("invalid provenance")
    normalized: dict[str, Any] = {}
    for key, value in provenance.items():
        if type(key) is not str:
            raise ProvenanceError("provenance keys must be strings")
        if value is not None and type(value) not in (str, int, float, bool):
            raise ProvenanceError("provenance values must be JSON scalar values")
        if type(value) is float and not math.isfinite(value):
            raise ProvenanceError("provenance values must be finite JSON scalar values")
        normalized[key] = value
    return normalized


_OfficialIqInputBase = namedtuple(
    "OfficialIqInput",
    (
        "id",
        "source_kind",
        "path",
        "sha256",
        "sample_rate_hz",
        "center_frequency_hz",
        "classification",
        "expected_jam_code",
        "expected_safe_failure_reason",
        "manifest_path",
    ),
    defaults=(None,),
)


class OfficialIqInput(_OfficialIqInputBase):
    __slots__ = ()

    @classmethod
    def _make(cls, iterable: Any) -> "OfficialIqInput":
        raise TypeError("OfficialIqInput._make is disabled")

    def _replace(self, /, **kwargs: Any) -> "OfficialIqInput":
        raise TypeError("OfficialIqInput._replace is disabled")


class SyntheticFixtureInput:
    __slots__ = ("path", "vector_id", "sha256", "bandwidth_hz", "synthesis_profile", "synthesis_version", "sample_rate_hz", "sps", "bt", "samples_sha256")

    def __new__(
        cls,
        path: Path,
        vector_id: str,
        sha256: str,
        bandwidth_hz: float,
        synthesis_profile: str,
        synthesis_version: str,
        sample_rate_hz: int,
        sps: int,
        bt: float,
        samples_sha256: str,
        *,
        _token: object | None = None,
    ) -> "SyntheticFixtureInput":
        if _token is not _SYNTHETIC_CAPABILITY_TOKEN:
            raise TypeError("SyntheticFixtureInput is created only by the fixture loader")
        self = super().__new__(cls)
        self.path = path
        self.vector_id = vector_id
        self.sha256 = sha256
        self.bandwidth_hz = bandwidth_hz
        self.synthesis_profile = synthesis_profile
        self.synthesis_version = synthesis_version
        self.sample_rate_hz = sample_rate_hz
        self.sps = sps
        self.bt = bt
        self.samples_sha256 = samples_sha256
        return self

    def __setattr__(self, name: str, value: Any) -> None:
        if hasattr(self, name):
            raise AttributeError("SyntheticFixtureInput is immutable")
        object.__setattr__(self, name, value)

    def __eq__(self, other: object) -> bool:
        return type(other) is type(self) and all(getattr(self, field) == getattr(other, field) for field in self.__slots__)


def _make_synthetic_fixture_input(**kwargs: Any) -> SyntheticFixtureInput:
    return SyntheticFixtureInput(**kwargs, _token=_SYNTHETIC_CAPABILITY_TOKEN)


def _is_official_input(value: object) -> bool:
    return type(value) is OfficialIqInput


def _validate_official_input_structure(value: object) -> OfficialIqInput:
    if not _is_official_input(value):
        raise ProvenanceError("official provenance requires an OfficialIqInput source capability")
    if not isinstance(value.manifest_path, Path):
        raise ProvenanceError("official provenance requires a manifest_path source capability")
    return value


def _validate_synthetic_input_structure(value: object) -> SyntheticFixtureInput:
    if type(value) is not SyntheticFixtureInput:
        raise ProvenanceError("synthetic provenance requires a fixture-loader source capability")
    return value


def source_identity(source_kind: SourceKind, provenance: Mapping[str, Any], source_capability: object | None = None) -> dict[str, str]:
    if type(source_kind) is not str or source_kind not in _SOURCE_KINDS:
        raise ProvenanceError("invalid source_kind")
    normalized = _scalar_provenance(provenance)
    if normalized.get("source_kind") != source_kind:
        raise ProvenanceError("invalid provenance source_kind")
    input_sha256 = normalized.get("input_sha256")
    if not isinstance(input_sha256, str) or not _SHA256_RE.fullmatch(input_sha256):
        raise ProvenanceError("invalid provenance input_sha256")
    identity = {"source_kind": source_kind, "input_sha256": input_sha256}
    if source_kind == "official_iq":
        official_input = _validate_official_input_structure(source_capability)
        manifest_id = normalized.get("manifest_id")
        input_path = normalized.get("input_path")
        if not isinstance(manifest_id, str) or not manifest_id.strip():
            raise ProvenanceError("invalid official_iq provenance manifest_id")
        if not isinstance(input_path, str) or not input_path.strip():
            raise ProvenanceError("invalid official_iq provenance input_path")
        if manifest_id != official_input.id or input_sha256 != official_input.sha256 or input_path != str(official_input.path):
            raise ProvenanceError("official provenance does not match source capability")
    else:
        vector_id = normalized.get("vector_id")
        if not isinstance(vector_id, str) or not vector_id.strip():
            raise ProvenanceError("invalid synthetic_vector provenance vector_id")
        if source_capability is None:
            return identity
        synthetic_input = _validate_synthetic_input_structure(source_capability)
        if vector_id != synthetic_input.vector_id:
            raise ProvenanceError("invalid synthetic_vector provenance vector_id")
        if normalized.get("input_path") != str(synthetic_input.path) or input_sha256 != synthetic_input.sha256:
            raise ProvenanceError("synthetic provenance does not match source capability")
        for key, expected in (
            ("bandwidth_hz", synthetic_input.bandwidth_hz),
            ("synthesis_profile", synthetic_input.synthesis_profile),
            ("synthesis_version", synthetic_input.synthesis_version),
            ("sample_rate_hz", synthetic_input.sample_rate_hz),
            ("sps", synthetic_input.sps),
            ("bt", synthetic_input.bt),
            ("samples_sha256", synthetic_input.samples_sha256),
        ):
            if normalized.get(key) != expected:
                raise ProvenanceError("synthetic provenance does not match source capability")
    return identity


_WaveformBase = namedtuple(
    "Waveform",
    ("samples", "sample_rate_hz", "source_kind", "provenance", "source_capability", "samples_sha256"),
    defaults=(None, None),
)


class Waveform(_WaveformBase):
    __slots__ = ()

    @classmethod
    def _make(cls, iterable: Any) -> "Waveform":
        raise TypeError("Waveform._make is disabled")

    def _replace(self, /, **kwargs: Any) -> "Waveform":
        raise TypeError("Waveform._replace is disabled")

    def __new__(cls, samples: np.ndarray, sample_rate_hz: int, source_kind: SourceKind, provenance: Mapping[str, Any], source_capability: OfficialIqInput | None = None, samples_sha256: str | None = None):
        if type(sample_rate_hz) is not int or sample_rate_hz <= 0:
            raise ProvenanceError("sample_rate_hz must be a positive integer")
        normalized_provenance = _scalar_provenance(provenance)
        source_identity(source_kind, normalized_provenance, source_capability)
        normalized_samples = np.asarray(samples, dtype=np.complex64)
        if normalized_samples.ndim != 1:
            raise ProvenanceError("samples must be a one-dimensional array")
        normalized_samples = np.array(normalized_samples, dtype=np.complex64, copy=True)
        normalized_samples.flags.writeable = False
        calculated_sha256 = hashlib.sha256(normalized_samples.tobytes(order="C")).hexdigest()
        if samples_sha256 is not None and samples_sha256 != calculated_sha256:
            raise ValueError("waveform sample digest does not match samples")
        return _WaveformBase.__new__(cls, normalized_samples, sample_rate_hz, source_kind, MappingProxyType(normalized_provenance), source_capability, calculated_sha256)

    def __reduce__(self) -> tuple[Any, tuple[Any, ...]]:
        return (type(self), (self.samples, self.sample_rate_hz, self.source_kind, dict(self.provenance), self.source_capability, self.samples_sha256))

    def __eq__(self, other: object) -> bool:
        if type(other) is not Waveform:
            return False
        other_waveform = other
        return (
            self.samples_sha256 == other_waveform.samples_sha256
            and self.sample_rate_hz == other_waveform.sample_rate_hz
            and self.source_kind == other_waveform.source_kind
            and dict(self.provenance) == dict(other_waveform.provenance)
            and self.source_capability == other_waveform.source_capability
        )

    def __ne__(self, other: object) -> bool:
        return not self == other

    def validate_samples(self) -> None:
        actual = hashlib.sha256(self.samples.tobytes(order="C")).hexdigest()
        if actual != self.samples_sha256:
            raise ValueError("waveform sample digest mismatch")

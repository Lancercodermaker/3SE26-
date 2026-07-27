from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np


SourceKind = Literal["official_iq", "synthetic_vector"]
Classification = Literal["confirmed_oracle", "candidate", "context_negative", "fault"]


@dataclass(frozen=True)
class OfficialIqInput:
    id: str
    source_kind: Literal["official_iq"]
    path: Path
    sha256: str
    sample_rate_hz: int
    center_frequency_hz: int
    classification: Classification
    expected_jam_code: str | None
    expected_safe_failure_reason: str | None


@dataclass(frozen=True)
class Waveform:
    samples: np.ndarray
    sample_rate_hz: int
    source_kind: SourceKind
    provenance: dict[str, Any]

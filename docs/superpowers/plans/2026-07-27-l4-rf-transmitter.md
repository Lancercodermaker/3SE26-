# L4 Dual-Engine SDR Transmitter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build an isolated, headless SDR transmitter that safely replays hash-verified official IQ recordings or synthesizes deterministic 2-GFSK test vectors, producing source-separated hardware evidence.

**Architecture:** `rf_transmitter` has two waveform adapters: `official_iq` validates and loads immutable complex-IQ files, while `synthetic_vector` serializes 15-byte air packets and modulates them. Both return the same `Waveform`, which is passed through an arm-gated `TransmitterRunner` and a narrow `TxDevice` interface. Evidence is finalized only after the transmitter has been stopped; source kind is copied into every assertion and cannot be rewritten by the runner.

**Tech Stack:** Python 3.10+, NumPy, standard-library JSON/hashlib/dataclasses, pytest; optional `pyadi-iio` only for the Pluto hardware adapter.

---

## Locked boundaries

- Work only in `E:\3SE26-worktrees\l4-rf-transmitter` on `codex/l4-rf-transmitter`.
- Do not edit `E:\3SE26-worktrees\wsl-protocol-integration` or `E:\sdr\iq_transmitter`.
- Do not add PTY, ROS2, A5 parser, or referee command dependencies to this repository. Synthetic vector bytes are deliberately opaque payload data; receiver/protocol interpretation remains external.
- Never commit official IQ files, generated IQ, device cache, or evidence output. Commit small JSON test vectors and manifests only.
- No task may invoke a non-dry-run transmission against hardware without a separate user authorization at execution time.

## Planned file structure

```text
pyproject.toml                         # package metadata, pytest configuration, optional hardware dependency
.gitignore                             # generated IQ, recordings, evidence and local device state
src/rf_transmitter/
  __init__.py                           # public version
  models.py                             # immutable run, RF profile, waveform and result data classes
  manifest.py                           # strict JSON manifest loading and SHA-256 verification
  airframe.py                           # 15-byte packet serialization and deterministic vector loading
  synth.py                              # 2-GFSK IQ generation and deterministic impairments
  official_iq.py                        # c64 IQ loading and deterministic resampling metadata
  device.py                             # TxDevice protocol, dry-run fake and optional Pluto adapter
  safety.py                             # arm token, bounded duration and profile validation
  evidence.py                           # atomic evidence bundle and assertions.json finalization
  runner.py                             # orchestration; stops output before evidence finalization
  cli.py                                # validate, dry-run and arm-gated run commands
tests/
  conftest.py                           # temporary-path and fake-device fixtures
  test_manifest.py                      # hash/metadata/input-kind guard tests
  test_airframe.py                      # 15-byte and cross-packet vector tests
  test_synth.py                         # waveform and deterministic impairment tests
  test_official_iq.py                   # c64 loading and resampling provenance tests
  test_safety.py                        # arm, duration, RF range and dry-run tests
  test_runner.py                        # source separation, stop-before-finalize and failure tests
  test_evidence.py                      # immutable bundle and assertion schema tests
fixtures/
  synthetic/cross_packet_0a06.json      # opaque byte vector spanning two air payloads
  manifests/example_official_iq.json    # external-path example; contains no recording data
docs/l4_rf_operator_zh.md               # safe operator workflow and claim boundary
```

### Task 1: Create the isolated Python package and ignore policy

**Files:**
- Create: `pyproject.toml`
- Create: `src/rf_transmitter/__init__.py`
- Create: `tests/test_package.py`
- Modify: `.gitignore`

- [ ] **Step 1: Write the failing import/version test**

```python
# tests/test_package.py
from rf_transmitter import __version__


def test_package_exposes_initial_version() -> None:
    assert __version__ == "0.1.0"
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `python -m pytest tests/test_package.py -q`

Expected: FAIL with `ModuleNotFoundError: No module named 'rf_transmitter'`.

- [ ] **Step 3: Add minimal package metadata, test path, and ignore rules**

```toml
# pyproject.toml
[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[project]
name = "robomaster-l4-rf-transmitter"
version = "0.1.0"
requires-python = ">=3.10"
dependencies = ["numpy>=1.24"]

[project.optional-dependencies]
hardware = ["pyadi-iio>=0.0.16"]
test = ["pytest>=8"]

[tool.pytest.ini_options]
pythonpath = ["src"]
testpaths = ["tests"]
```

```python
# src/rf_transmitter/__init__.py
__version__ = "0.1.0"
```

Append exactly these paths to `.gitignore`:

```gitignore
# L4 RF inputs and generated artifacts
recordings/
generated_iq/
evidence/
.rf-transmitter/
*.c64
```

- [ ] **Step 4: Run the focused test and ignore check**

Run: `python -m pytest tests/test_package.py -q; git check-ignore -q recordings/example.c64; git check-ignore -q evidence/run/assertions.json`

Expected: `1 passed`; both `git check-ignore` commands exit 0.

- [ ] **Step 5: Commit the package boundary**

```bash
git add pyproject.toml .gitignore src/rf_transmitter/__init__.py tests/test_package.py
git commit -m "chore: scaffold isolated L4 transmitter package"
```

### Task 2: Define immutable run models and hash-verified manifests

**Files:**
- Create: `src/rf_transmitter/models.py`
- Create: `src/rf_transmitter/manifest.py`
- Create: `tests/test_manifest.py`
- Create: `fixtures/manifests/example_official_iq.json`

- [ ] **Step 1: Write failing manifest tests for success, hash mismatch, and source classification**

```python
# tests/test_manifest.py
import hashlib
import json
from pathlib import Path

import pytest

from rf_transmitter.manifest import ManifestError, load_official_iq_manifest


def test_loads_hash_verified_official_iq(tmp_path: Path) -> None:
    iq = tmp_path / "capture.c64"
    iq.write_bytes(b"official-iq")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"id": "oracle-1", "source_kind": "official_iq", "path": str(iq), "sha256": hashlib.sha256(iq.read_bytes()).hexdigest(), "sample_rate_hz": 1_000_000, "center_frequency_hz": 433_200_000, "classification": "confirmed_oracle", "expected": {"jam_code": "fcYqTc"}}), encoding="utf-8")
    loaded = load_official_iq_manifest(manifest)
    assert loaded.source_kind == "official_iq"
    assert loaded.expected_jam_code == "fcYqTc"


def test_rejects_mismatched_recording_hash_before_transmit(tmp_path: Path) -> None:
    iq = tmp_path / "capture.c64"
    iq.write_bytes(b"changed")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"id": "oracle-1", "source_kind": "official_iq", "path": str(iq), "sha256": "0" * 64, "sample_rate_hz": 1_000_000, "center_frequency_hz": 433_200_000, "classification": "fault", "expected": {"safe_failure_reason": "hash_mismatch"}}), encoding="utf-8")
    with pytest.raises(ManifestError, match="sha256 mismatch"):
        load_official_iq_manifest(manifest)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_manifest.py -q`

Expected: FAIL with `ModuleNotFoundError` for `rf_transmitter.manifest`.

- [ ] **Step 3: Implement the model and loader with no implicit defaults**

```python
# src/rf_transmitter/models.py
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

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
```

```python
# src/rf_transmitter/manifest.py
import hashlib
import json
from pathlib import Path
from rf_transmitter.models import OfficialIqInput

class ManifestError(ValueError):
    pass

def load_official_iq_manifest(path: Path) -> OfficialIqInput:
    data = json.loads(path.read_text(encoding="utf-8"))
    required = {"id", "source_kind", "path", "sha256", "sample_rate_hz", "center_frequency_hz", "classification", "expected"}
    if set(data) != required or data["source_kind"] != "official_iq":
        raise ManifestError("invalid official_iq manifest schema")
    recording = Path(data["path"])
    actual = hashlib.sha256(recording.read_bytes()).hexdigest()
    if actual != data["sha256"]:
        raise ManifestError("sha256 mismatch")
    expected = data["expected"]
    return OfficialIqInput(data["id"], "official_iq", recording, actual, data["sample_rate_hz"], data["center_frequency_hz"], data["classification"], expected.get("jam_code"), expected.get("safe_failure_reason"))
```

Create `fixtures/manifests/example_official_iq.json` with the same schema but the literal placeholder path `recordings/replace-locally.c64`; do not use it in an executable test.

- [ ] **Step 4: Run manifest tests and the full suite**

Run: `python -m pytest tests/test_manifest.py -q; python -m pytest -q`

Expected: all tests PASS.

- [ ] **Step 5: Commit manifest integrity guards**

```bash
git add src/rf_transmitter/models.py src/rf_transmitter/manifest.py tests/test_manifest.py fixtures/manifests/example_official_iq.json
git commit -m "feat: validate official IQ manifests before replay"
```

### Task 3: Implement air-packet vectors and deterministic 2-GFSK synthesis

**Files:**
- Create: `src/rf_transmitter/airframe.py`
- Create: `src/rf_transmitter/synth.py`
- Create: `tests/test_airframe.py`
- Create: `tests/test_synth.py`
- Create: `fixtures/synthetic/cross_packet_0a06.json`

- [ ] **Step 1: Write failing tests for the 27-byte air packet and the illustrated cross-packet vector**

```python
# tests/test_airframe.py
from rf_transmitter.airframe import AIR_HEADER, INTERFERENCE_ACCESS_CODE, build_air_packet, bytes_to_msb_bits, join_payloads

def test_air_packet_is_access_code_plus_header_plus_15_bytes() -> None:
    packet = build_air_packet(INTERFERENCE_ACCESS_CODE, bytes([0xCC]) * 15)
    assert len(packet) == 27
    assert packet[:8] == bytes.fromhex("16 E8 D3 77 15 1C 71 2D")
    assert packet[8:12] == AIR_HEADER == bytes.fromhex("00 0F 00 0F")

def test_cross_packet_vector_preserves_opaque_15_byte_slices() -> None:
    first = bytes.fromhex("CC CC CC CC CC CC CC CC CC CC A5 06 00 07 91")
    second = bytes.fromhex("06 0A 61 62 63 64 65 66 16 E2 DD DD DD DD DD")
    assert join_payloads([first, second])[10:25] == bytes.fromhex("A5 06 00 07 91 06 0A 61 62 63 64 65 66 16 E2")

def test_air_packet_bits_are_msb_first() -> None:
    assert bytes_to_msb_bits(bytes([0xB2])).tolist() == [1, 0, 1, 1, 0, 0, 1, 0]
```

- [ ] **Step 2: Run the airframe tests to verify they fail**

Run: `python -m pytest tests/test_airframe.py -q`

Expected: FAIL with `ModuleNotFoundError` for `rf_transmitter.airframe`.

- [ ] **Step 3: Implement packet serialization and a fixed-reference modulator**

```python
# src/rf_transmitter/airframe.py
INFORMATION_ACCESS_CODE = bytes.fromhex("2F 6F 4C 74 B9 14 49 2E")
INTERFERENCE_ACCESS_CODE = bytes.fromhex("16 E8 D3 77 15 1C 71 2D")
AIR_HEADER = bytes.fromhex("00 0F 00 0F")

def build_air_packet(access_code: bytes, payload: bytes) -> bytes:
    if len(access_code) != 8 or len(payload) != 15:
        raise ValueError("air packet requires 8-byte access code and 15-byte payload")
    return access_code + AIR_HEADER + payload

def join_payloads(payloads: list[bytes]) -> bytes:
    if any(len(payload) != 15 for payload in payloads):
        raise ValueError("every payload must be 15 bytes")
    return b"".join(payloads)

def bytes_to_msb_bits(data: bytes):
    import numpy as np
    return np.unpackbits(np.frombuffer(data, dtype=np.uint8), bitorder="big")
```

```python
# src/rf_transmitter/synth.py
import numpy as np

def gfsk_iq(bits: np.ndarray, *, sample_rate_hz: int, sps: int, bt: float, bandwidth_hz: float) -> np.ndarray:
    if sample_rate_hz != 1_000_000 or sps != 52 or bt != 0.35:
        raise ValueError("only the locked V1.5 synthesis profile is supported")
    symbols = bits.astype(np.float64) * 2.0 - 1.0
    taps_t = np.arange(-2.0, 2.0 + 1.0 / sps, 1.0 / sps)
    taps = np.exp(-2.0 * (np.pi * np.sqrt(np.log(2.0)) / bt * taps_t) ** 2)
    shaped = np.convolve(np.repeat(symbols, sps), taps / taps.sum(), mode="same")
    sensitivity = 2.0 * np.pi * (bandwidth_hz / 2.0 - sample_rate_hz / sps) / sample_rate_hz
    return np.exp(1j * np.cumsum(shaped * sensitivity)).astype(np.complex64)

def synthesize_air_packets(packets: list[bytes], *, bandwidth_hz: float) -> np.ndarray:
    from rf_transmitter.airframe import bytes_to_msb_bits
    if not packets or any(len(packet) != 27 for packet in packets):
        raise ValueError("synthetic input requires one or more 27-byte air packets")
    return gfsk_iq(bytes_to_msb_bits(b"".join(packets)), sample_rate_hz=1_000_000, sps=52, bt=0.35, bandwidth_hz=bandwidth_hz)
```

Add tests asserting that `synthesize_air_packets([packet], bandwidth_hz=940_000)` consumes 216 bits and returns 11,232 IQ samples for one 27-byte packet, has `complex64` dtype, unit magnitude within `1e-5`, and returns byte-identical output from two calls. Add `cross_packet_0a06.json` with two hex payload strings matching the test.

- [ ] **Step 4: Run synthesis tests**

Run: `python -m pytest tests/test_airframe.py tests/test_synth.py -q`

Expected: all tests PASS.

- [ ] **Step 5: Commit the controlled waveform engine**

```bash
git add src/rf_transmitter/airframe.py src/rf_transmitter/synth.py tests/test_airframe.py tests/test_synth.py fixtures/synthetic/cross_packet_0a06.json
git commit -m "feat: synthesize deterministic 15-byte GFSK vectors"
```

### Task 4: Add official IQ loading and explicit resampling provenance

**Files:**
- Create: `src/rf_transmitter/official_iq.py`
- Create: `tests/test_official_iq.py`
- Modify: `src/rf_transmitter/models.py`

- [ ] **Step 1: Write failing tests for c64 loading, no-op native-rate replay, and recorded resampling**

```python
# tests/test_official_iq.py
import numpy as np
from pathlib import Path
from rf_transmitter.official_iq import load_c64, prepare_official_waveform

def test_load_c64_keeps_complex_samples_unchanged(tmp_path: Path) -> None:
    source = np.array([1 + 2j, -3 + 4j], dtype=np.complex64)
    path = tmp_path / "official.c64"
    source.tofile(path)
    assert np.array_equal(load_c64(path), source)

def test_native_rate_replay_has_no_resampling_provenance(tmp_path: Path) -> None:
    path = tmp_path / "official.c64"
    np.ones(8, dtype=np.complex64).tofile(path)
    waveform = prepare_official_waveform(path, input_rate_hz=1_000_000, output_rate_hz=1_000_000)
    assert waveform.provenance["resample"] == "none"

def test_rate_change_is_deterministic_and_disclosed(tmp_path: Path) -> None:
    path = tmp_path / "official.c64"
    np.arange(8, dtype=np.float32).astype(np.complex64).tofile(path)
    waveform = prepare_official_waveform(path, input_rate_hz=1_000_000, output_rate_hz=500_000)
    assert waveform.provenance == {"resample": "linear", "input_rate_hz": 1_000_000, "output_rate_hz": 500_000}
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_official_iq.py -q`

Expected: FAIL with `ModuleNotFoundError` for `rf_transmitter.official_iq`.

- [ ] **Step 3: Implement the common waveform model and loader**

```python
# append to src/rf_transmitter/models.py
import numpy as np
from typing import Any

@dataclass(frozen=True)
class Waveform:
    samples: np.ndarray
    sample_rate_hz: int
    source_kind: SourceKind
    provenance: dict[str, Any]
```

```python
# src/rf_transmitter/official_iq.py
from pathlib import Path
import numpy as np
from rf_transmitter.models import Waveform

def load_c64(path: Path) -> np.ndarray:
    samples = np.fromfile(path, dtype=np.complex64)
    if samples.size == 0:
        raise ValueError("official IQ file is empty")
    return samples

def prepare_official_waveform(path: Path, *, input_rate_hz: int, output_rate_hz: int) -> Waveform:
    samples = load_c64(path)
    if input_rate_hz == output_rate_hz:
        return Waveform(samples, output_rate_hz, "official_iq", {"resample": "none"})
    positions = np.linspace(0, samples.size - 1, round(samples.size * output_rate_hz / input_rate_hz))
    resampled = np.interp(positions, np.arange(samples.size), samples.real) + 1j * np.interp(positions, np.arange(samples.size), samples.imag)
    return Waveform(resampled.astype(np.complex64), output_rate_hz, "official_iq", {"resample": "linear", "input_rate_hz": input_rate_hz, "output_rate_hz": output_rate_hz})
```

- [ ] **Step 4: Run focused and complete T0 tests**

Run: `python -m pytest tests/test_official_iq.py -q; python -m pytest -q`

Expected: all tests PASS.

- [ ] **Step 5: Commit replay provenance**

```bash
git add src/rf_transmitter/models.py src/rf_transmitter/official_iq.py tests/test_official_iq.py
git commit -m "feat: load official IQ with replay provenance"
```

### Task 5: Implement hardware-independent safety gates and transmitter abstraction

**Files:**
- Create: `src/rf_transmitter/safety.py`
- Create: `src/rf_transmitter/device.py`
- Create: `tests/test_safety.py`

- [ ] **Step 1: Write failing arm, duration, range, dry-run and stop tests**

```python
# tests/test_safety.py
import numpy as np
import pytest
from rf_transmitter.device import FakeTxDevice
from rf_transmitter.safety import SafetyError, TxProfile, validate_request

def test_real_transmit_requires_exact_arm_token() -> None:
    profile = TxProfile("ip:192.168.2.1", 1_000_000, 433_200_000, -60.0, 1.0, 2.0)
    with pytest.raises(SafetyError, match="arm token"):
        validate_request(profile, dry_run=False, arm_token=None)

def test_dry_run_never_calls_hardware() -> None:
    device = FakeTxDevice()
    device.transmit(np.ones(4, dtype=np.complex64), dry_run=True)
    assert device.calls == ["dry_run"]

def test_profile_rejects_unbounded_or_out_of_band_request() -> None:
    with pytest.raises(SafetyError, match="duration"):
        validate_request(TxProfile("x", 1_000_000, 433_200_000, -60.0, 0.0, 0.0), dry_run=True, arm_token=None)
```

- [ ] **Step 2: Run the safety tests to verify they fail**

Run: `python -m pytest tests/test_safety.py -q`

Expected: FAIL with `ModuleNotFoundError` for `rf_transmitter.device`.

- [ ] **Step 3: Implement strict safety validation and a fake device**

```python
# src/rf_transmitter/safety.py
from dataclasses import dataclass

class SafetyError(ValueError):
    pass

@dataclass(frozen=True)
class TxProfile:
    uri: str
    sample_rate_hz: int
    center_frequency_hz: int
    gain_db: float
    amplitude: float
    duration_s: float

def validate_request(profile: TxProfile, *, dry_run: bool, arm_token: str | None) -> None:
    if not 0.1 <= profile.duration_s <= 30.0:
        raise SafetyError("duration must be between 0.1 and 30 seconds")
    if not 400_000_000 <= profile.center_frequency_hz <= 500_000_000:
        raise SafetyError("center frequency outside controlled 400-500 MHz band")
    if not 0.0 < profile.amplitude <= 1.0:
        raise SafetyError("amplitude must be in (0, 1]")
    if not dry_run and arm_token != "I_CONFIRM_CONTROLLED_RF":
        raise SafetyError("explicit arm token required for transmit")
```

```python
# src/rf_transmitter/device.py
from typing import Protocol
import numpy as np

class TxDevice(Protocol):
    def transmit(self, samples: np.ndarray, *, dry_run: bool) -> None: ...
    def stop(self) -> None: ...

class FakeTxDevice:
    def __init__(self) -> None:
        self.calls: list[str] = []
    def transmit(self, samples: np.ndarray, *, dry_run: bool) -> None:
        self.calls.append("dry_run" if dry_run else "transmit")
    def stop(self) -> None:
        self.calls.append("stop")
```

- [ ] **Step 4: Run safety tests and complete T0/T1 unit suite**

Run: `python -m pytest tests/test_safety.py -q; python -m pytest -q`

Expected: all tests PASS and no real device is contacted.

- [ ] **Step 5: Commit safety gates**

```bash
git add src/rf_transmitter/safety.py src/rf_transmitter/device.py tests/test_safety.py
git commit -m "feat: gate transmitter requests with explicit arm safety"
```

### Task 6: Add evidence bundles and a stop-before-finalize runner

**Files:**
- Create: `src/rf_transmitter/evidence.py`
- Create: `src/rf_transmitter/runner.py`
- Create: `tests/test_evidence.py`
- Create: `tests/test_runner.py`

- [ ] **Step 1: Write failing tests for source immutability and device stop ordering**

```python
# tests/test_runner.py
import json
import numpy as np
from pathlib import Path
from rf_transmitter.device import FakeTxDevice
from rf_transmitter.models import Waveform
from rf_transmitter.runner import TransmitterRunner
from rf_transmitter.safety import TxProfile

def test_runner_stops_device_before_finalizing_evidence(tmp_path: Path) -> None:
    device = FakeTxDevice()
    runner = TransmitterRunner(device=device, evidence_root=tmp_path)
    waveform = Waveform(np.ones(8, dtype=np.complex64), 1_000_000, "synthetic_vector", {"vector_id": "cross-packet"})
    result = runner.run(waveform, TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="synthetic_vector_generated")
    assert device.calls == ["dry_run", "stop"]
    assert json.loads(result.assertions_path.read_text())["source_kind"] == "synthetic_vector"

def test_runner_refuses_to_relabel_synthetic_as_official(tmp_path: Path) -> None:
    runner = TransmitterRunner(device=FakeTxDevice(), evidence_root=tmp_path)
    waveform = Waveform(np.ones(8, dtype=np.complex64), 1_000_000, "synthetic_vector", {})
    result = runner.run(waveform, TxProfile("fake", 1_000_000, 433_200_000, -60.0, 1.0, 1.0), dry_run=True, arm_token=None, assertion_name="synthetic_vector_generated")
    assert "official" not in result.assertions_path.read_text()
```

- [ ] **Step 2: Run the runner tests to verify they fail**

Run: `python -m pytest tests/test_runner.py tests/test_evidence.py -q`

Expected: FAIL with `ModuleNotFoundError` for `rf_transmitter.runner`.

- [ ] **Step 3: Implement atomic evidence and orchestrator ordering**

```python
# src/rf_transmitter/evidence.py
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
    payload = {"source_kind": source_kind, "profile": profile, "provenance": provenance, "assertions": [{"name": assertion_name, "passed": passed}], "safe_failure_reason": safe_failure_reason}
    assertions = run_dir / "assertions.json"
    assertions.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return EvidenceResult(run_dir, assertions)
```

```python
# src/rf_transmitter/runner.py
from rf_transmitter.device import TxDevice
from rf_transmitter.evidence import EvidenceResult, finalize_evidence
from rf_transmitter.models import Waveform
from rf_transmitter.safety import TxProfile, validate_request

class TransmitterRunner:
    def __init__(self, *, device: TxDevice, evidence_root):
        self.device, self.evidence_root = device, evidence_root
    def run(self, waveform: Waveform, profile: TxProfile, *, dry_run: bool, arm_token: str | None, assertion_name: str) -> EvidenceResult:
        validate_request(profile, dry_run=dry_run, arm_token=arm_token)
        try:
            self.device.transmit(waveform.samples * profile.amplitude, dry_run=dry_run)
        finally:
            self.device.stop()
        return finalize_evidence(self.evidence_root, source_kind=waveform.source_kind, profile=profile.__dict__, provenance=waveform.provenance, assertion_name=assertion_name, passed=True)
```

Add `tests/test_evidence.py` cases that parse `assertions.json`, assert one boolean PASS/FAIL field per assertion, and assert a fault failure records `safe_failure_reason`.

- [ ] **Step 4: Run evidence/runner tests and the full suite**

Run: `python -m pytest tests/test_evidence.py tests/test_runner.py -q; python -m pytest -q`

Expected: all tests PASS.

- [ ] **Step 5: Commit source-separated evidence**

```bash
git add src/rf_transmitter/evidence.py src/rf_transmitter/runner.py tests/test_evidence.py tests/test_runner.py
git commit -m "feat: record source-separated RF run evidence"
```

### Task 7: Add CLI commands, optional Pluto adapter, and a Chinese T2 operator runbook

**Files:**
- Create: `src/rf_transmitter/cli.py`
- Modify: `src/rf_transmitter/device.py`
- Create: `tests/test_cli.py`
- Create: `docs/l4_rf_operator_zh.md`

- [ ] **Step 1: Write failing CLI tests proving validation/dry-run do not arm hardware**

```python
# tests/test_cli.py
from rf_transmitter.cli import build_parser

def test_dry_run_is_the_default_and_arm_is_explicit() -> None:
    args = build_parser().parse_args(["synthetic", "fixtures/synthetic/cross_packet_0a06.json"])
    assert args.dry_run is True
    assert args.arm_token is None

def test_non_dry_run_requires_opt_in_flag() -> None:
    args = build_parser().parse_args(["official", "fixtures/manifests/example_official_iq.json", "--transmit", "--arm-token", "I_CONFIRM_CONTROLLED_RF"])
    assert args.dry_run is False
```

- [ ] **Step 2: Run the CLI test to verify it fails**

Run: `python -m pytest tests/test_cli.py -q`

Expected: FAIL with `ModuleNotFoundError` for `rf_transmitter.cli`.

- [ ] **Step 3: Implement explicit command parsing and the optional hardware boundary**

```python
# src/rf_transmitter/cli.py
import argparse

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rf-transmitter")
    subcommands = parser.add_subparsers(dest="input_kind", required=True)
    for name in ("official", "synthetic"):
        command = subcommands.add_parser(name)
        command.add_argument("input")
        command.add_argument("--transmit", action="store_false", dest="dry_run", default=True)
        command.add_argument("--arm-token")
        command.add_argument("--uri", default="ip:192.168.2.1")
        command.add_argument("--duration-s", type=float, default=1.0)
    return parser
```

Append a `PlutoTxDevice` to `device.py` that imports `adi` inside `__init__`, raises `RuntimeError("install .[hardware] to use Pluto")` if unavailable, sets only `sample_rate`, `tx_lo`, `tx_hardwaregain_chan0`, `tx_rf_bandwidth`, and calls `tx_destroy_buffer()` in `stop()`. Do not instantiate it in tests.

Write `docs/l4_rf_operator_zh.md` with these exact sections: `受控环境前提`, `录波清单校验`, `dry-run`, `显式 arm 发射`, `T2 接收端/协议切片联调`, `证据判读`, `紧急停止`, and `禁止的结论`. In the command examples, dry-run is shown first; the only transmit example includes `--transmit --arm-token I_CONFIRM_CONTROLLED_RF` and states it needs separate operator authorization.

- [ ] **Step 4: Run CLI/full tests and static documentation checks**

Run: `python -m pytest tests/test_cli.py -q; python -m pytest -q; rg -n "I_CONFIRM_CONTROLLED_RF|禁止的结论|dry-run" docs/l4_rf_operator_zh.md`

Expected: all tests PASS; the three required runbook phrases are found.

- [ ] **Step 5: Commit the operator boundary**

```bash
git add src/rf_transmitter/cli.py src/rf_transmitter/device.py tests/test_cli.py docs/l4_rf_operator_zh.md
git commit -m "feat: add safe headless transmitter CLI"
```

### Task 8: Execute only T0/T1 acceptance and prepare a manual T2 evidence manifest

**Files:**
- Create: `tests/test_acceptance_contract.py`
- Create: `fixtures/manifests/t2_controlled_loopback.template.json`
- Modify: `docs/l4_rf_operator_zh.md`

- [ ] **Step 1: Write failing acceptance-contract tests**

```python
# tests/test_acceptance_contract.py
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
```

- [ ] **Step 2: Run the acceptance tests to verify the missing template fails**

Run: `python -m pytest tests/test_acceptance_contract.py -q`

Expected: FAIL with `FileNotFoundError` for the T2 template.

- [ ] **Step 3: Add the non-executable manual T2 template**

```json
{
  "input": {"kind": "official_iq", "manifest": "recordings/local-manifest.json"},
  "tx_profile": {"uri": "ip:192.168.2.1", "sample_rate_hz": 1000000, "center_frequency_hz": 433200000, "gain_db": -60.0, "amplitude": 0.1, "duration_s": 1.0},
  "safety": {"controlled_environment": true, "arm_required": true, "attenuation_reference": "record before run"},
  "expectation": {"classification": "confirmed_oracle", "jam_code": "fcYqTc"}
}
```

Append a T2 checklist to `docs/l4_rf_operator_zh.md`: verify the file hash, record attenuation, run dry-run, obtain separate authorization, arm once, capture receiver/protocol outputs, then check `assertions.json`. State that the plan does not authorize the actual RF transmission.

- [ ] **Step 4: Run final safe verification**

Run: `python -m pytest -q; git diff --check; git status --short`

Expected: all T0/T1 tests PASS; `git diff --check` prints nothing; status lists only the intended template/runbook changes before commit.

- [ ] **Step 5: Commit safe acceptance preparation**

```bash
git add tests/test_acceptance_contract.py fixtures/manifests/t2_controlled_loopback.template.json docs/l4_rf_operator_zh.md
git commit -m "test: prepare controlled T2 RF acceptance contract"
```

## Plan self-review

- **Spec coverage:** Tasks 2 and 4 implement external recording metadata, hash verification and recorded resampling; Tasks 3 and 4 implement the two source adapters; Tasks 5 and 7 enforce headless arm-gated device control; Task 6 implements evidence and source separation; Tasks 1 and 8 preserve repository/artefact isolation; Tasks 7 and 8 document manual T2/T3 boundaries.
- **Intentional deferral:** T2/T3 are hardware activities and are not automated or authorized by this plan. Task 8 prepares their evidence contract only.
- **Type consistency:** `Waveform`, `TxProfile`, `TxDevice`, `SafetyError`, `EvidenceResult`, and `TransmitterRunner` are defined before later tasks use them. `source_kind` remains one of `official_iq` or `synthetic_vector` throughout.
- **Placeholder scan:** The plan contains no unassigned implementation placeholders; the local recording path in the example manifest is deliberately non-executable and is covered by the operator checklist.

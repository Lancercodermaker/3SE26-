import hashlib
from pathlib import Path

import numpy as np

from rf_transmitter.manifest import ManifestError, _load_official_iq_manifest_metadata, load_official_iq_manifest
from rf_transmitter.models import OfficialIqInput, ProvenanceError, Waveform, _is_official_input, source_identity


def _decode_c64(data: bytes) -> np.ndarray:
    itemsize = np.dtype(np.complex64).itemsize
    if len(data) % itemsize:
        raise ValueError("official IQ bytes are not aligned to complex64 samples")
    samples = np.frombuffer(data, dtype=np.complex64).copy()
    if samples.size == 0:
        raise ValueError("official IQ file is empty")
    return samples


def load_c64(path: Path) -> np.ndarray:
    return _decode_c64(Path(path).read_bytes())


def _resample_samples(samples: np.ndarray, input_rate_hz: int, output_rate_hz: int) -> np.ndarray:
    if input_rate_hz == output_rate_hz:
        return samples.astype(np.complex64, copy=True)
    output_count = round(samples.size * output_rate_hz / input_rate_hz)
    if output_count <= 0:
        raise ValueError("resampling produced an empty waveform")
    positions = np.linspace(0, samples.size - 1, output_count)
    resampled = np.interp(positions, np.arange(samples.size), samples.real) + 1j * np.interp(positions, np.arange(samples.size), samples.imag)
    return resampled.astype(np.complex64)


def verify_official_waveform(waveform: Waveform) -> dict[str, str]:
    if type(waveform) is not Waveform or waveform.source_kind != "official_iq":
        raise TypeError("verify_official_waveform requires an official Waveform")
    waveform.validate_samples()
    identity = source_identity(waveform.source_kind, waveform.provenance, waveform.source_capability)
    official_input = waveform.source_capability
    current_input = load_official_iq_manifest(official_input.manifest_path)
    if current_input != official_input:
        raise ProvenanceError("official input does not match current manifest")
    data = official_input.path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != official_input.sha256:
        raise ValueError("official recording sha256 mismatch")
    source_samples = _decode_c64(data)
    provenance = waveform.provenance
    resample = provenance.get("resample")
    algorithm = provenance.get("resample_algorithm")
    version = provenance.get("resample_version")
    output_sample_count = provenance.get("output_sample_count")
    if version != "1" or type(output_sample_count) is not int:
        raise ProvenanceError("official waveform resampling metadata is invalid")
    if resample == "none":
        if algorithm != "none" or waveform.sample_rate_hz != official_input.sample_rate_hz:
            raise ProvenanceError("official waveform resampling metadata mismatch")
        expected_samples = source_samples
    elif resample == "linear":
        if algorithm != "linear" or type(provenance.get("input_rate_hz")) is not int or type(provenance.get("output_rate_hz")) is not int or provenance.get("input_rate_hz") != official_input.sample_rate_hz or provenance.get("output_rate_hz") != waveform.sample_rate_hz:
            raise ProvenanceError("official waveform resampling metadata mismatch")
        expected_samples = _resample_samples(source_samples, official_input.sample_rate_hz, waveform.sample_rate_hz)
    else:
        raise ProvenanceError("official waveform resampling metadata is invalid")
    if output_sample_count != expected_samples.size or waveform.samples.size != output_sample_count:
        raise ProvenanceError("official waveform output sample count mismatch")
    expected_digest = hashlib.sha256(expected_samples.tobytes(order="C")).hexdigest()
    if expected_digest != waveform.samples_sha256:
        raise ValueError("official waveform samples do not match current recording")
    return identity


def verify_waveform_source(waveform: Waveform) -> dict[str, str]:
    if not isinstance(waveform, Waveform):
        raise TypeError("waveform must be a Waveform")
    if waveform.source_kind == "official_iq":
        return verify_official_waveform(waveform)
    waveform.validate_samples()
    return source_identity(waveform.source_kind, waveform.provenance, waveform.source_capability)


def prepare_official_waveform(official_input: OfficialIqInput, *, output_rate_hz: int) -> Waveform:
    if not _is_official_input(official_input):
        raise TypeError("prepare_official_waveform requires a verified OfficialIqInput manifest")
    if not isinstance(output_rate_hz, int) or isinstance(output_rate_hz, bool) or output_rate_hz <= 0:
        raise ValueError("output_rate_hz must be a positive integer")
    if not isinstance(official_input.manifest_path, Path):
        raise ManifestError("invalid official_iq manifest")

    try:
        metadata = _load_official_iq_manifest_metadata(official_input.manifest_path)
    except ManifestError:
        raise
    except (OSError, TypeError, ValueError, UnicodeError, KeyError, AttributeError, RuntimeError, RecursionError) as exc:
        raise ManifestError("invalid official_iq manifest") from exc
    if tuple(official_input) != metadata.as_input_fields():
        raise ProvenanceError("official input does not match manifest")
    try:
        data = official_input.path.read_bytes()
    except (OSError, TypeError, ValueError, AttributeError, RuntimeError) as exc:
        raise ManifestError("invalid official_iq manifest") from exc
    actual = hashlib.sha256(data).hexdigest()
    if actual != metadata.sha256:
        raise ValueError("sha256 mismatch")
    input_rate_hz = official_input.sample_rate_hz
    samples = _decode_c64(data)
    provenance = {
        "source_kind": "official_iq",
        "manifest_id": official_input.id,
        "input_sha256": official_input.sha256,
        "input_path": str(official_input.path),
    }
    if input_rate_hz == output_rate_hz:
        provenance["resample"] = "none"
        provenance.update({"resample_algorithm": "none", "resample_version": "1", "output_sample_count": int(samples.size)})
        return Waveform(samples, output_rate_hz, "official_iq", provenance, official_input)
    resampled = _resample_samples(samples, input_rate_hz, output_rate_hz)
    provenance.update({"resample": "linear", "input_rate_hz": input_rate_hz, "output_rate_hz": output_rate_hz, "resample_algorithm": "linear", "resample_version": "1", "output_sample_count": int(resampled.size)})
    return Waveform(resampled, output_rate_hz, "official_iq", provenance, official_input)

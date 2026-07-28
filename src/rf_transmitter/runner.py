import math
from pathlib import Path

from rf_transmitter.device import TxDevice
from rf_transmitter.evidence import EvidenceResult, finalize_evidence
from rf_transmitter.official_iq import verify_waveform_source
from rf_transmitter.models import Waveform
from rf_transmitter.safety import SafetyError, TxProfile, validate_request, validate_waveform


class TransmitterRunner:
    def __init__(self, *, device: TxDevice, evidence_root: Path):
        self.device = device
        self.evidence_root = evidence_root

    def run(self, waveform: Waveform, profile: TxProfile, *, dry_run: bool, arm_token: str | None, assertion_name: str) -> EvidenceResult:
        if not isinstance(waveform, Waveform):
            raise TypeError("waveform must be a Waveform")
        verify_waveform_source(waveform)
        validate_request(profile, dry_run=dry_run, arm_token=arm_token)
        validate_waveform(waveform, expected_sample_rate_hz=profile.sample_rate_hz)
        sample_count = math.floor(profile.duration_s * waveform.sample_rate_hz)
        if sample_count <= 0:
            raise SafetyError("duration does not permit a non-empty transmit buffer")
        samples = waveform.samples[:sample_count]
        if samples.size == 0:
            raise SafetyError("waveform samples must not be empty")
        safe_failure_reason: str | None = None
        try:
            self.device.transmit(samples * profile.amplitude, dry_run=dry_run, arm_token=arm_token)
        except BaseException:
            safe_failure_reason = "device_transmit_error"
        try:
            self.device.stop()
        except BaseException:
            safe_failure_reason = "device_stop_error"
        passed = safe_failure_reason is None
        return finalize_evidence(
            self.evidence_root,
            waveform=waveform,
            profile=profile.__dict__,
            assertion_name=assertion_name,
            passed=passed,
            safe_failure_reason=safe_failure_reason,
        )

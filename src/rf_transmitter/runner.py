import math
from pathlib import Path

import numpy as np

from rf_transmitter.device import TxDevice
from rf_transmitter.evidence import EvidenceResult, finalize_evidence, finalize_failure_evidence
from rf_transmitter.official_iq import verify_waveform_source
from rf_transmitter.models import Waveform
from rf_transmitter.safety import SafetyError, TxProfile, validate_request, validate_waveform


class TransmitterRunner:
    def __init__(self, *, device: TxDevice, evidence_root: Path):
        self.device = device
        self.evidence_root = evidence_root

    def run(self, waveform: Waveform, profile: TxProfile, *, dry_run: bool, arm_token: str | None, assertion_name: str, assertion_passed: bool) -> EvidenceResult:
        safe_failure_reason: str | None = None
        failure_error: BaseException | None = None
        transmit_attempted = False
        source_verified = False
        try:
            if not isinstance(assertion_passed, bool):
                raise TypeError("assertion_passed must be boolean")
            if not isinstance(waveform, Waveform):
                raise TypeError("waveform must be a Waveform")
            verify_waveform_source(waveform)
            source_verified = True
            validate_request(profile, dry_run=dry_run, arm_token=arm_token)
            validate_waveform(waveform, expected_sample_rate_hz=profile.sample_rate_hz)
            sample_count = math.floor(profile.duration_s * waveform.sample_rate_hz)
            if sample_count <= 0:
                raise SafetyError("duration does not permit a non-empty transmit buffer")
            if waveform.samples.size < sample_count:
                samples = np.resize(waveform.samples, sample_count)
            else:
                samples = waveform.samples[:sample_count]
            if samples.size == 0:
                raise SafetyError("waveform samples must not be empty")
            transmit_attempted = True
            self.device.transmit(samples * profile.amplitude, dry_run=dry_run, arm_token=arm_token)
        except BaseException as error:
            failure_error = error
            safe_failure_reason = "device_transmit_error" if transmit_attempted else "input_validation_error"

        try:
            self.device.stop()
        except BaseException as error:
            failure_error = error
            safe_failure_reason = "device_stop_error"

        if safe_failure_reason is None:
            try:
                return finalize_evidence(
                    self.evidence_root,
                    waveform=waveform,
                    profile=profile.__dict__,
                    assertion_name=assertion_name,
                    passed=assertion_passed,
                    safe_failure_reason=None if assertion_passed else "oracle_not_evaluated",
                )
            except BaseException as error:
                failure_error = error
                safe_failure_reason = "evidence_verification_error"
        elif source_verified:
            try:
                return finalize_evidence(
                    self.evidence_root,
                    waveform=waveform,
                    profile=profile.__dict__,
                    assertion_name=assertion_name,
                    passed=False,
                    safe_failure_reason=safe_failure_reason,
                )
            except BaseException:
                pass

        return finalize_failure_evidence(
            self.evidence_root,
            waveform=waveform,
            profile=getattr(profile, "__dict__", {}),
            assertion_name=assertion_name,
            safe_failure_reason=safe_failure_reason or "run_failed",
            verification_error=failure_error,
        )

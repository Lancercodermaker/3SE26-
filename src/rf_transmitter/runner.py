from pathlib import Path

from rf_transmitter.device import TxDevice
from rf_transmitter.evidence import EvidenceResult, finalize_evidence
from rf_transmitter.models import Waveform
from rf_transmitter.safety import TxProfile, validate_request


class TransmitterRunner:
    def __init__(self, *, device: TxDevice, evidence_root: Path):
        self.device = device
        self.evidence_root = evidence_root

    def run(self, waveform: Waveform, profile: TxProfile, *, dry_run: bool, arm_token: str | None, assertion_name: str) -> EvidenceResult:
        validate_request(profile, dry_run=dry_run, arm_token=arm_token)
        try:
            self.device.transmit(waveform.samples * profile.amplitude, dry_run=dry_run)
        finally:
            self.device.stop()
        return finalize_evidence(self.evidence_root, source_kind=waveform.source_kind, profile=profile.__dict__, provenance=waveform.provenance, assertion_name=assertion_name, passed=True)

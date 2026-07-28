import math
from dataclasses import dataclass

import numpy as np

from rf_transmitter.models import Waveform


class SafetyError(ValueError):
    pass


ARM_TOKEN = "I_CONFIRM_CONTROLLED_RF"
PLUTO_MIN_GAIN_DB = -89.75
PLUTO_MAX_GAIN_DB = 0.0
PLUTO_MAX_BANDWIDTH_HZ = 56_000_000


@dataclass(frozen=True)
class TxProfile:
    uri: str
    sample_rate_hz: int
    center_frequency_hz: int
    gain_db: float
    amplitude: float
    duration_s: float
    bandwidth_hz: int = 940_000


def require_arm_token(arm_token: str | None) -> None:
    if arm_token != ARM_TOKEN:
        raise SafetyError("explicit arm token required for transmit")


def validate_gain(gain_db: float) -> None:
    if not math.isfinite(gain_db) or not PLUTO_MIN_GAIN_DB <= gain_db <= PLUTO_MAX_GAIN_DB:
        raise SafetyError("gain outside controlled Pluto-safe range")


def validate_sample_rate(sample_rate_hz: int) -> None:
    if type(sample_rate_hz) is not int or sample_rate_hz <= 0:
        raise SafetyError("sample rate must be a positive integer")


def validate_center_frequency(center_frequency_hz: int) -> None:
    if type(center_frequency_hz) is not int or not 400_000_000 <= center_frequency_hz <= 500_000_000:
        raise SafetyError("center frequency outside controlled 400-500 MHz band")


def validate_bandwidth(bandwidth_hz: int) -> None:
    if type(bandwidth_hz) is not int or not 0 < bandwidth_hz <= PLUTO_MAX_BANDWIDTH_HZ:
        raise SafetyError("bandwidth outside controlled Pluto-safe range")


def validate_request(profile: TxProfile, *, dry_run: bool, arm_token: str | None) -> None:
    if not 0.1 <= profile.duration_s <= 30.0:
        raise SafetyError("duration must be between 0.1 and 30 seconds")
    validate_sample_rate(profile.sample_rate_hz)
    validate_bandwidth(profile.bandwidth_hz)
    validate_center_frequency(profile.center_frequency_hz)
    if not 0.0 < profile.amplitude <= 1.0:
        raise SafetyError("amplitude must be in (0, 1]")
    validate_gain(profile.gain_db)
    if not dry_run:
        require_arm_token(arm_token)


def validate_iq_samples(samples: np.ndarray) -> None:
    if not isinstance(samples, np.ndarray) or samples.ndim != 1 or not np.iscomplexobj(samples):
        raise SafetyError("IQ samples must be a one-dimensional complex array")
    if samples.size == 0:
        raise SafetyError("waveform samples must not be empty")
    if not np.isfinite(samples).all():
        raise SafetyError("IQ samples must be finite")
    if np.max(np.abs(samples)) > 1.0:
        raise SafetyError("IQ sample peak magnitude must be at most 1")


def validate_waveform(waveform: Waveform, *, expected_sample_rate_hz: int) -> None:
    if waveform.sample_rate_hz != expected_sample_rate_hz:
        raise SafetyError("waveform sample rate does not match transmit profile sample rate")
    validate_iq_samples(waveform.samples)

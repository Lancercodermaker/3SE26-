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

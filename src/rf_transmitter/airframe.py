import numpy as np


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


def bytes_to_msb_bits(data: bytes) -> np.ndarray:
    return np.unpackbits(np.frombuffer(data, dtype=np.uint8), bitorder="big")

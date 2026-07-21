"""V1.3.1 A5 referee protocol codec — encode/decode game-state, radar-info,
and key-verification frames with production CRC8/CRC16.

Frame format (from RefereeProtocol.hpp):
    | SOF     | data_length | seq   | CRC8    | cmd_id  | data   | CRC16    |
    | 1-byte  | 2-byte LE   | 1-byte| 1-byte  | 2-byte  | n-byte | 2-byte   |

    - CRC8 covers bytes 0-3 (SOF + data_length + seq)
    - CRC16 covers bytes 0 to (7 + data_length - 1)
    - Total frame size = data_length + 9

CRC algorithm replicated EXACTLY from production src/radar_referee/src/CRC.cpp.
"""

from __future__ import annotations

import struct
from typing import Any, Dict, Optional, Tuple

# ═══════════════════════════════════════════════════════════════════════════════
# CRC8 — exact table from CRC.cpp
# ═══════════════════════════════════════════════════════════════════════════════

CRC8_INIT: int = 0xFF

_CRC8_TAB: Tuple[int, ...] = (
    0x00, 0x5E, 0xBC, 0xE2, 0x61, 0x3F, 0xDD, 0x83, 0xC2, 0x9C, 0x7E, 0x20, 0xA3, 0xFD, 0x1F, 0x41,
    0x9D, 0xC3, 0x21, 0x7F, 0xFC, 0xA2, 0x40, 0x1E, 0x5F, 0x01, 0xE3, 0xBD, 0x3E, 0x60, 0x82, 0xDC,
    0x23, 0x7D, 0x9F, 0xC1, 0x42, 0x1C, 0xFE, 0xA0, 0xE1, 0xBF, 0x5D, 0x03, 0x80, 0xDE, 0x3C, 0x62,
    0xBE, 0xE0, 0x02, 0x5C, 0xDF, 0x81, 0x63, 0x3D, 0x7C, 0x22, 0xC0, 0x9E, 0x1D, 0x43, 0xA1, 0xFF,
    0x46, 0x18, 0xFA, 0xA4, 0x27, 0x79, 0x9B, 0xC5, 0x84, 0xDA, 0x38, 0x66, 0xE5, 0xBB, 0x59, 0x07,
    0xDB, 0x85, 0x67, 0x39, 0xBA, 0xE4, 0x06, 0x58, 0x19, 0x47, 0xA5, 0xFB, 0x78, 0x26, 0xC4, 0x9A,
    0x65, 0x3B, 0xD9, 0x87, 0x04, 0x5A, 0xB8, 0xE6, 0xA7, 0xF9, 0x1B, 0x45, 0xC6, 0x98, 0x7A, 0x24,
    0xF8, 0xA6, 0x44, 0x1A, 0x99, 0xC7, 0x25, 0x7B, 0x3A, 0x64, 0x86, 0xD8, 0x5B, 0x05, 0xE7, 0xB9,
    0x8C, 0xD2, 0x30, 0x6E, 0xED, 0xB3, 0x51, 0x0F, 0x4E, 0x10, 0xF2, 0xAC, 0x2F, 0x71, 0x93, 0xCD,
    0x11, 0x4F, 0xAD, 0xF3, 0x70, 0x2E, 0xCC, 0x92, 0xD3, 0x8D, 0x6F, 0x31, 0xB2, 0xEC, 0x0E, 0x50,
    0xAF, 0xF1, 0x13, 0x4D, 0xCE, 0x90, 0x72, 0x2C, 0x6D, 0x33, 0xD1, 0x8F, 0x0C, 0x52, 0xB0, 0xEE,
    0x32, 0x6C, 0x8E, 0xD0, 0x53, 0x0D, 0xEF, 0xB1, 0xF0, 0xAE, 0x4C, 0x12, 0x91, 0xCF, 0x2D, 0x73,
    0xCA, 0x94, 0x76, 0x28, 0xAB, 0xF5, 0x17, 0x49, 0x08, 0x56, 0xB4, 0xEA, 0x69, 0x37, 0xD5, 0x8B,
    0x57, 0x09, 0xEB, 0xB5, 0x36, 0x68, 0x8A, 0xD4, 0x95, 0xCB, 0x29, 0x77, 0xF4, 0xAA, 0x48, 0x16,
    0xE9, 0xB7, 0x55, 0x0B, 0x88, 0xD6, 0x34, 0x6A, 0x2B, 0x75, 0x97, 0xC9, 0x4A, 0x14, 0xF6, 0xA8,
    0x74, 0x2A, 0xC8, 0x96, 0x15, 0x4B, 0xA9, 0xF7, 0xB6, 0xE8, 0x0A, 0x54, 0xD7, 0x89, 0x6B, 0x35,
)


def crc8_compute(data: bytes, init: int = CRC8_INIT) -> int:
    """Replicate Get_CRC8_Check_Sum from production CRC.cpp."""
    uc_crc = init
    for byte in data:
        uc_index = (uc_crc ^ byte) & 0xFF
        uc_crc = _CRC8_TAB[uc_index]
    return uc_crc


def crc8_verify(msg: bytes) -> bool:
    """Replicate Verify_CRC8_Check_Sum: CRC over msg[0..-2], compare with msg[-1]."""
    if len(msg) <= 2:
        return False
    expected = crc8_compute(msg[:-1])
    return expected == msg[-1]


def crc8_append(data: bytes) -> bytes:
    """Replicate Append_CRC8_Check_Sum: compute CRC over data, append."""
    if len(data) < 2:
        return data
    crc = crc8_compute(data)
    return data + bytes([crc])


# ═══════════════════════════════════════════════════════════════════════════════
# CRC16 — exact table from CRC.cpp
# ═══════════════════════════════════════════════════════════════════════════════

CRC16_INIT: int = 0xFFFF

_CRC16_TAB: Tuple[int, ...] = (
    0x0000, 0x1189, 0x2312, 0x329B, 0x4624, 0x57AD, 0x6536, 0x74BF,
    0x8C48, 0x9DC1, 0xAF5A, 0xBED3, 0xCA6C, 0xDBE5, 0xE97E, 0xF8F7,
    0x1081, 0x0108, 0x3393, 0x221A, 0x56A5, 0x472C, 0x75B7, 0x643E,
    0x9CC9, 0x8D40, 0xBFDB, 0xAE52, 0xDAED, 0xCB64, 0xF9FF, 0xE876,
    0x2102, 0x308B, 0x0210, 0x1399, 0x6726, 0x76AF, 0x4434, 0x55BD,
    0xAD4A, 0xBCC3, 0x8E58, 0x9FD1, 0xEB6E, 0xFAE7, 0xC87C, 0xD9F5,
    0x3183, 0x200A, 0x1291, 0x0318, 0x77A7, 0x662E, 0x54B5, 0x453C,
    0xBDCB, 0xAC42, 0x9ED9, 0x8F50, 0xFBEF, 0xEA66, 0xD8FD, 0xC974,
    0x4204, 0x538D, 0x6116, 0x709F, 0x0420, 0x15A9, 0x2732, 0x36BB,
    0xCE4C, 0xDFC5, 0xED5E, 0xFCD7, 0x8868, 0x99E1, 0xAB7A, 0xBAF3,
    0x5285, 0x430C, 0x7197, 0x601E, 0x14A1, 0x0528, 0x37B3, 0x263A,
    0xDECD, 0xCF44, 0xFDDF, 0xEC56, 0x98E9, 0x8960, 0xBBFB, 0xAA72,
    0x6306, 0x728F, 0x4014, 0x519D, 0x2522, 0x34AB, 0x0630, 0x17B9,
    0xEF4E, 0xFEC7, 0xCC5C, 0xDDD5, 0xA96A, 0xB8E3, 0x8A78, 0x9BF1,
    0x7387, 0x620E, 0x5095, 0x411C, 0x35A3, 0x242A, 0x16B1, 0x0738,
    0xFFCF, 0xEE46, 0xDCDD, 0xCD54, 0xB9EB, 0xA862, 0x9AF9, 0x8B70,
    0x8408, 0x9581, 0xA71A, 0xB693, 0xC22C, 0xD3A5, 0xE13E, 0xF0B7,
    0x0840, 0x19C9, 0x2B52, 0x3ADB, 0x4E64, 0x5FED, 0x6D76, 0x7CFF,
    0x9489, 0x8500, 0xB79B, 0xA612, 0xD2AD, 0xC324, 0xF1BF, 0xE036,
    0x18C1, 0x0948, 0x3BD3, 0x2A5A, 0x5EE5, 0x4F6C, 0x7DF7, 0x6C7E,
    0xA50A, 0xB483, 0x8618, 0x9791, 0xE32E, 0xF2A7, 0xC03C, 0xD1B5,
    0x2942, 0x38CB, 0x0A50, 0x1BD9, 0x6F66, 0x7EEF, 0x4C74, 0x5DFD,
    0xB58B, 0xA402, 0x9699, 0x8710, 0xF3AF, 0xE226, 0xD0BD, 0xC134,
    0x39C3, 0x284A, 0x1AD1, 0x0B58, 0x7FE7, 0x6E6E, 0x5CF5, 0x4D7C,
    0xC60C, 0xD785, 0xE51E, 0xF497, 0x8028, 0x91A1, 0xA33A, 0xB2B3,
    0x4A44, 0x5BCD, 0x6956, 0x78DF, 0x0C60, 0x1DE9, 0x2F72, 0x3EFB,
    0xD68D, 0xC704, 0xF59F, 0xE416, 0x90A9, 0x8120, 0xB3BB, 0xA232,
    0x5AC5, 0x4B4C, 0x79D7, 0x685E, 0x1CE1, 0x0D68, 0x3FF3, 0x2E7A,
    0xE70E, 0xF687, 0xC41C, 0xD595, 0xA12A, 0xB0A3, 0x8238, 0x93B1,
    0x6B46, 0x7ACF, 0x4854, 0x59DD, 0x2D62, 0x3CEB, 0x0E70, 0x1FF9,
    0xF78F, 0xE606, 0xD49D, 0xC514, 0xB1AB, 0xA022, 0x92B9, 0x8330,
    0x7BC7, 0x6A4E, 0x58D5, 0x495C, 0x3DE3, 0x2C6A, 0x1EF1, 0x0F78,
)


def crc16_compute(data: bytes, init: int = CRC16_INIT) -> int:
    """Replicate Get_CRC16_Check_Sum from production CRC.cpp."""
    w_crc = init & 0xFFFF
    for byte in data:
        ch_data = byte
        w_crc = ((w_crc >> 8) ^ _CRC16_TAB[(w_crc ^ ch_data) & 0xFF]) & 0xFFFF
    return w_crc


def crc16_verify(msg: bytes) -> bool:
    """Replicate Verify_CRC16_Check_Sum: CRC over msg[0..-3], compare with msg[-2], msg[-1] (LE)."""
    if len(msg) <= 2:
        return False
    expected = crc16_compute(msg[:-2])
    expected_low = expected & 0xFF
    expected_high = (expected >> 8) & 0xFF
    return (expected_low == msg[-2] and expected_high == msg[-1])


def crc16_append(data: bytes) -> bytes:
    """Replicate Append_CRC16_Check_Sum: compute CRC over data, append (low byte first)."""
    crc = crc16_compute(data)
    return data + struct.pack("<H", crc)


# ═══════════════════════════════════════════════════════════════════════════════
# Frame helpers
# ═══════════════════════════════════════════════════════════════════════════════

SOF: int = 0xA5
FRAME_HEADER_SIZE: int = 5
CMD_ID_SIZE: int = 2
FRAME_TAIL_SIZE: int = 2


def _build_frame_header(data_length: int, seq: int) -> bytes:
    """Build the 5-byte frame header: SOF + data_length(2 LE) + seq + CRC8."""
    header = bytes([SOF]) + struct.pack("<H", data_length) + struct.pack("B", seq)
    return crc8_append(header)


def _build_full_frame(cmd_id: int, payload: bytes, seq: int) -> bytes:
    """Build a complete A5 frame."""
    data_length = len(payload)
    header = _build_frame_header(data_length, seq)
    body = header + struct.pack("<H", cmd_id) + payload
    return crc16_append(body)


def _parse_frame_header(frame: bytes) -> Tuple[int, int, int]:
    """Parse the 5-byte frame header. Returns (data_length, seq, crc8_valid)."""
    if len(frame) < 5 or frame[0] != SOF:
        raise ValueError(f"Invalid frame: SOF byte missing or frame too short ({len(frame)} bytes)")
    data_length = struct.unpack("<H", frame[1:3])[0]
    seq = frame[3]
    crc_ok = crc8_verify(frame[:5])
    return data_length, seq, crc_ok


# ═══════════════════════════════════════════════════════════════════════════════
# 0x0001 — Game State
# Data: game_type(4b)|game_progress(4b) + stage_remain_time(2B LE) + SyncTimeStamp(8B LE) = 11 bytes
# ═══════════════════════════════════════════════════════════════════════════════

GAME_STATE_CMD_ID: int = 0x0001
GAME_STATE_DATA_SIZE: int = 11


def encode_game_state(
    state: Dict[str, Any],
    seq: int = 0,
) -> bytes:
    """Encode a game state dict into a complete 0x0001 A5 frame.

    Args:
        state: Dict with keys game_type, game_progress, stage_remain_time, sync_timestamp.
        seq: Frame sequence number (0-255).

    Returns:
        Complete A5 frame bytes.
    """
    game_type = state.get("game_type", 1) & 0x0F
    game_progress = state.get("game_progress", 0) & 0x0F
    stage_remain_time = state.get("stage_remain_time", 0)
    sync_timestamp = state.get("sync_timestamp", 0)

    # Byte 0: game_type (low nibble) | game_progress (high nibble)
    flags = (game_type & 0x0F) | ((game_progress & 0x0F) << 4)

    payload = struct.pack("<B", flags)
    payload += struct.pack("<H", stage_remain_time)
    payload += struct.pack("<Q", sync_timestamp)

    assert len(payload) == GAME_STATE_DATA_SIZE, f"Game state payload {len(payload)} != {GAME_STATE_DATA_SIZE}"

    return _build_full_frame(GAME_STATE_CMD_ID, payload, seq)


def decode_game_state(frame: bytes) -> Dict[str, Any]:
    """Decode a 0x0001 game state A5 frame.

    Returns:
        Dict with keys: game_type, game_progress, stage_remain_time, sync_timestamp,
        seq, cmd_id, data_length, crc8_ok, crc16_ok.
    """
    if len(frame) < FRAME_HEADER_SIZE + CMD_ID_SIZE + GAME_STATE_DATA_SIZE + FRAME_TAIL_SIZE:
        raise ValueError(f"Game state frame too short: {len(frame)} bytes")

    data_length, seq, crc8_ok = _parse_frame_header(frame)
    if data_length > 128:
        raise ValueError(f"data_length {data_length} exceeds protocol maximum 128")

    crc16_ok = crc16_verify(frame)

    cmd_id = struct.unpack("<H", frame[5:7])[0]
    if cmd_id != GAME_STATE_CMD_ID:
        raise ValueError(f"Expected cmd_id=0x{GAME_STATE_CMD_ID:04X}, got 0x{cmd_id:04X}")

    # Payload starts at offset 7
    payload = frame[7: 7 + data_length]
    if len(payload) < GAME_STATE_DATA_SIZE:
        raise ValueError(f"Game state payload too short: {len(payload)} bytes")

    flags = payload[0]
    game_type = flags & 0x0F
    game_progress = (flags >> 4) & 0x0F
    stage_remain_time = struct.unpack("<H", payload[1:3])[0]
    sync_timestamp = struct.unpack("<Q", payload[3:11])[0]

    return {
        "game_type": game_type,
        "game_progress": game_progress,
        "stage_remain_time": stage_remain_time,
        "sync_timestamp": sync_timestamp,
        "seq": seq,
        "cmd_id": cmd_id,
        "data_length": data_length,
        "crc8_ok": crc8_ok,
        "crc16_ok": crc16_ok,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# 0x020E — Radar Info
# Data: radar_info(1 byte) — bits 3-4=level, bit 5=key_mutable
# ═══════════════════════════════════════════════════════════════════════════════

RADAR_INFO_CMD_ID: int = 0x020E
RADAR_INFO_DATA_SIZE: int = 1


def encode_radar_info_0x020e(
    level: int,
    key_mutable: bool,
    seq: int = 0,
) -> bytes:
    """Encode a 0x020E radar-info A5 frame.

    Args:
        level: Radar interference level (0-3).
        key_mutable: Whether key mutation is allowed (0x020E bit 5).
        seq: Frame sequence number.

    Returns:
        Complete A5 frame bytes.
    """
    radar_info = ((level & 0x03) << 3) | ((1 if key_mutable else 0) << 5)
    payload = bytes([radar_info & 0xFF])
    return _build_full_frame(RADAR_INFO_CMD_ID, payload, seq)


def decode_radar_info_0x020e(frame: bytes) -> Dict[str, Any]:
    """Decode a 0x020E radar-info A5 frame.

    Returns:
        Dict with keys: radar_level, key_mutable, seq, cmd_id, crc8_ok, crc16_ok,
        radar_info_raw.
    """
    if len(frame) < FRAME_HEADER_SIZE + CMD_ID_SIZE + RADAR_INFO_DATA_SIZE + FRAME_TAIL_SIZE:
        raise ValueError(f"Radar info frame too short: {len(frame)} bytes")

    data_length, seq, crc8_ok = _parse_frame_header(frame)
    if data_length > 128:
        raise ValueError(f"data_length {data_length} exceeds protocol maximum 128")

    crc16_ok = crc16_verify(frame)

    cmd_id = struct.unpack("<H", frame[5:7])[0]
    if cmd_id != RADAR_INFO_CMD_ID:
        raise ValueError(f"Expected cmd_id=0x{RADAR_INFO_CMD_ID:04X}, got 0x{cmd_id:04X}")

    radar_info_raw = frame[7]
    radar_level = (radar_info_raw >> 3) & 0x03
    key_mutable = bool((radar_info_raw >> 5) & 0x01)

    return {
        "radar_level": radar_level,
        "key_mutable": key_mutable,
        "radar_info_raw": radar_info_raw,
        "seq": seq,
        "cmd_id": cmd_id,
        "crc8_ok": crc8_ok,
        "crc16_ok": crc16_ok,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# 0x0301/0x0121 — Key Verification (Type-2)
# Data: data_cmd_id(2B) + sender_id(2B) + receiver_id(2B) + user_data(8B minimum)
# user_data layout for type-2 key verification:
#   [0] = radar_cmd (monotonically increasing)
#   [1] = 2 (password_cmd = type-2)
#   [2..7] = 6-byte ASCII key
# ═══════════════════════════════════════════════════════════════════════════════

ROBOT_INTERACTION_CMD_ID: int = 0x0301
DATA_CMD_ID_RADAR: int = 0x0121
RECEIVER_ID_REFEREE: int = 0x8080
KEY_VERIFICATION_TYPE: int = 2
KEY_USER_DATA_SIZE: int = 8  # radar_cmd(1) + password_cmd(1) + key(6)


def encode_key_verification(
    radar_cmd: int,
    key_bytes: bytes,
    sender_id: int = 0x0009,
    seq: int = 0,
) -> bytes:
    """Encode a V1.3.1 type-2 key verification frame (0x0301/0x0121).

    Args:
        radar_cmd: Monotonically increasing radar command counter.
        key_bytes: 6-byte ASCII alphanumeric key.
        sender_id: Radar station ID (default 0x0009 for RED station 9).
        seq: Frame sequence number.

    Returns:
        Complete A5 frame bytes.
    """
    if len(key_bytes) != 6:
        raise ValueError(f"Key must be exactly 6 bytes, got {len(key_bytes)}")

    # data_cmd_id + sender_id + receiver_id + user_data
    payload = struct.pack("<H", DATA_CMD_ID_RADAR)      # 2 bytes: 0x0121
    payload += struct.pack("<H", sender_id)              # 2 bytes
    payload += struct.pack("<H", RECEIVER_ID_REFEREE)    # 2 bytes: 0x8080
    payload += struct.pack("B", radar_cmd & 0xFF)        # 1 byte: radar_cmd
    payload += struct.pack("B", KEY_VERIFICATION_TYPE)    # 1 byte: type-2
    payload += key_bytes[:6]                              # 6 bytes: key

    return _build_full_frame(ROBOT_INTERACTION_CMD_ID, payload, seq)


def decode_0x0301(frame: bytes) -> Dict[str, Any]:
    """Decode a 0x0301 robot interaction A5 frame (key verification response).

    Returns:
        Dict with keys: cmd_id, data_cmd_id, sender_id, receiver_id,
        radar_cmd, password_type, key (6 bytes), seq, crc8_ok, crc16_ok.
    """
    if len(frame) < FRAME_HEADER_SIZE + CMD_ID_SIZE + FRAME_TAIL_SIZE:
        raise ValueError(f"0x0301 frame too short: {len(frame)} bytes")

    data_length, seq, crc8_ok = _parse_frame_header(frame)
    if data_length > 128:
        raise ValueError(f"data_length {data_length} exceeds protocol maximum 128")

    crc16_ok = crc16_verify(frame)

    cmd_id = struct.unpack("<H", frame[5:7])[0]
    if cmd_id != ROBOT_INTERACTION_CMD_ID:
        raise ValueError(f"Expected cmd_id=0x{ROBOT_INTERACTION_CMD_ID:04X}, got 0x{cmd_id:04X}")

    payload = frame[7: 7 + data_length]

    if len(payload) < 6:
        raise ValueError(f"0x0301 payload too short: {len(payload)} bytes")

    data_cmd_id = struct.unpack("<H", payload[0:2])[0]
    sender_id = struct.unpack("<H", payload[2:4])[0]
    receiver_id = struct.unpack("<H", payload[4:6])[0]

    user_data = payload[6:]
    radar_cmd = user_data[0] if len(user_data) > 0 else 0
    password_type = user_data[1] if len(user_data) > 1 else 0
    key = bytes(user_data[2:8]) if len(user_data) >= 8 else b""

    return {
        "cmd_id": cmd_id,
        "data_cmd_id": data_cmd_id,
        "sender_id": sender_id,
        "receiver_id": receiver_id,
        "radar_cmd": radar_cmd,
        "password_type": password_type,
        "key": key,
        "seq": seq,
        "data_length": data_length,
        "crc8_ok": crc8_ok,
        "crc16_ok": crc16_ok,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# Fault builders — for testing error recovery
# ═══════════════════════════════════════════════════════════════════════════════


def corrupt_crc8(frame: bytes) -> bytes:
    """Return a copy of frame with the CRC8 byte (offset 4) corrupted."""
    if len(frame) < 5:
        return frame
    corrupted = bytearray(frame)
    corrupted[4] = (corrupted[4] + 1) & 0xFF  # flip CRC8
    return bytes(corrupted)


def corrupt_crc16(frame: bytes) -> bytes:
    """Return a copy of frame with one CRC16 byte corrupted."""
    if len(frame) < 2:
        return frame
    corrupted = bytearray(frame)
    corrupted[-1] = (corrupted[-1] + 1) & 0xFF  # flip last byte of CRC16
    return bytes(corrupted)


def truncate_frame(frame: bytes, new_len: int) -> bytes:
    """Return a truncated copy of frame at new_len bytes."""
    return frame[:new_len]


def add_noise_prefix(frame: bytes, noise_bytes: bytes) -> bytes:
    """Return frame with noise bytes prepended (tests re-synchronization)."""
    return noise_bytes + frame

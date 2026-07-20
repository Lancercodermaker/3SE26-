"""Tests for A5 protocol codec (Task 6 RED phase)."""

import struct

import pytest


# ── RED phase: these imports will fail until the modules are created ──


class TestCRC8:
    """CRC8 algorithm correctness tests — must replicate production CRC.cpp exactly."""

    def test_crc8_empty(self):
        from integration.wsl_closed_loop.a5_codec import crc8_compute

        # CRC8([]) with init=0xFF returns 0xFF (no iterations)
        assert crc8_compute(b"") == 0xFF

    def test_crc8_single_byte(self):
        from integration.wsl_closed_loop.a5_codec import crc8_compute

        # CRC8([0x00]) — pre-computed from production table
        assert crc8_compute(b"\x00") == 0x35

    def test_crc8_frame_header(self):
        from integration.wsl_closed_loop.a5_codec import crc8_compute

        # CRC8([0xA5, 0x01, 0x00, 0x00]) — typical frame header
        assert crc8_compute(b"\xA5\x01\x00\x00") == 0x68

    def test_crc8_verify_valid(self):
        from integration.wsl_closed_loop.a5_codec import crc8_verify

        # [0xA5, 0x01, 0x00, 0x00, 0x68] — CRC8 at position 4
        assert crc8_verify(b"\xA5\x01\x00\x00\x68") is True

    def test_crc8_verify_invalid(self):
        from integration.wsl_closed_loop.a5_codec import crc8_verify

        # Wrong CRC8 value
        assert crc8_verify(b"\xA5\x01\x00\x00\xFF") is False

    def test_crc8_corruption_detected(self):
        """A single bit flip in the header causes CRC8 failure."""
        from integration.wsl_closed_loop.a5_codec import crc8_verify

        valid = bytearray(b"\xA5\x01\x00\x00\x68")
        assert crc8_verify(bytes(valid)) is True
        # Flip one bit in the data_length byte
        valid[1] ^= 0x01
        assert crc8_verify(bytes(valid)) is False

    def test_crc8_round_trip(self):
        """Compute CRC8, append, then verify."""
        from integration.wsl_closed_loop.a5_codec import crc8_compute, crc8_verify, crc8_append

        data = b"\xA5\x0B\x00\x05"  # data_length=11, seq=5
        msg = crc8_append(data)
        assert len(msg) == len(data) + 1
        assert crc8_verify(msg) is True


class TestCRC16:
    """CRC16 algorithm correctness tests."""

    def test_crc16_empty(self):
        from integration.wsl_closed_loop.a5_codec import crc16_compute

        assert crc16_compute(b"") == 0xFFFF

    def test_crc16_verify_valid(self):
        from integration.wsl_closed_loop.a5_codec import crc16_compute, crc16_verify

        # CRC16 of full frame data (SOF through end of data, excluding CRC16)
        # Build a test frame: SOF + data_length(2) + seq + CRC8 + cmd_id(2) + 1 byte data
        data = b"\xA5\x01\x00\x05\x68\x01\x00\x00"  # 8 bytes total (game_state with empty data)
        crc = crc16_compute(data)
        frame = data + struct.pack("<H", crc)
        assert crc16_verify(frame) is True

    def test_crc16_corruption_detected(self):
        """A single bit flip in the data causes CRC16 failure."""
        from integration.wsl_closed_loop.a5_codec import crc16_compute, crc16_verify

        data = b"\xA5\x01\x00\x05\x68\x01\x00\x00"
        crc = crc16_compute(data)
        frame = bytearray(data + struct.pack("<H", crc))
        assert crc16_verify(bytes(frame)) is True
        # Flip one bit in the data
        frame[7] ^= 0x01
        assert crc16_verify(bytes(frame)) is False

    def test_crc16_round_trip(self):
        """Compute CRC16, append, then verify."""
        from integration.wsl_closed_loop.a5_codec import crc16_compute, crc16_verify, crc16_append

        data = b"\xA5\x0B\x00\x10\x42\x01\x00" + b"\x00" * 11
        frame = crc16_append(data)
        assert len(frame) == len(data) + 2
        assert crc16_verify(frame) is True


class TestGameStateCodec:
    """0x0001 game state frame encode/decode."""

    def test_game_state_round_trip(self):
        from integration.wsl_closed_loop.a5_codec import encode_game_state, decode_game_state

        original = {
            "game_type": 1,
            "game_progress": 4,
            "stage_remain_time": 300,
            "sync_timestamp": 0x123456789ABCDEF0,
        }
        seq = 7
        frame = encode_game_state(original, seq=seq)
        assert isinstance(frame, bytes)
        assert len(frame) > 9  # frame header(5) + cmd_id(2) + data(11) + CRC16(2)

        decoded = decode_game_state(frame)
        assert decoded["game_type"] == original["game_type"]
        assert decoded["game_progress"] == original["game_progress"]
        assert decoded["stage_remain_time"] == original["stage_remain_time"]
        assert decoded["sync_timestamp"] == original["sync_timestamp"]
        assert decoded["seq"] == seq

    def test_game_state_defaults(self):
        from integration.wsl_closed_loop.a5_codec import encode_game_state, decode_game_state

        defaults = {
            "game_type": 1,
            "game_progress": 0,
            "stage_remain_time": 0,
            "sync_timestamp": 0,
        }
        frame = encode_game_state(defaults)
        decoded = decode_game_state(frame)
        assert decoded["game_type"] == 1
        assert decoded["game_progress"] == 0
        assert decoded["stage_remain_time"] == 0
        assert decoded["sync_timestamp"] == 0


class TestRadarInfoCodec:
    """0x020E radar info frame encode/decode."""

    def test_0x020e_round_trip(self):
        from integration.wsl_closed_loop.a5_codec import (
            encode_radar_info_0x020e,
            decode_radar_info_0x020e,
        )

        for level in (1, 2, 3):
            for key_mutable in (True, False):
                frame = encode_radar_info_0x020e(level=level, key_mutable=key_mutable)
                assert isinstance(frame, bytes)
                decoded = decode_radar_info_0x020e(frame)
                assert decoded["radar_level"] == level, f"level={level}, mutable={key_mutable}"
                assert decoded["key_mutable"] == key_mutable, f"level={level}, mutable={key_mutable}"

    def test_0x020e_level_bits(self):
        from integration.wsl_closed_loop.a5_codec import encode_radar_info_0x020e

        # Level bits are bits 3-4; key_mutable is bit 5
        l1 = encode_radar_info_0x020e(level=1, key_mutable=False)
        l2 = encode_radar_info_0x020e(level=2, key_mutable=False)
        l3 = encode_radar_info_0x020e(level=3, key_mutable=False)
        assert l1 != l2 != l3


class TestKeyVerificationCodec:
    """0x0301/0x0121 key verification frame encode/decode."""

    def test_key_verification_encode(self):
        from integration.wsl_closed_loop.a5_codec import encode_key_verification

        frame = encode_key_verification(
            radar_cmd=5,
            key_bytes=b"ABC123",
            sender_id=0x0009,
        )
        assert isinstance(frame, bytes)
        # Verify structure: SOF + frame_header + cmd_id=0x0301 + robot_interaction_data + CRC16
        assert frame[0] == 0xA5
        # cmd_id should be 0x0301 at offset 5 (little-endian)
        cmd_id = frame[5] | (frame[6] << 8)
        assert cmd_id == 0x0301

    def test_key_verification_contains_sub_cmd(self):
        from integration.wsl_closed_loop.a5_codec import encode_key_verification

        frame = encode_key_verification(
            radar_cmd=1,
            key_bytes=b"K1K1K1",
            sender_id=0x0009,
        )
        # data_cmd_id is the first 2 bytes of the interaction data at offset 7
        sub_cmd = frame[7] | (frame[8] << 8)
        assert sub_cmd == 0x0121

        # receiver_id should be 0x8080 (at offset 11)
        receiver = frame[11] | (frame[12] << 8)
        assert receiver == 0x8080

        # user_data[0] = radar_cmd
        assert frame[13] == 1
        # user_data[1] = 2 (type-2)
        assert frame[14] == 2
        # user_data[2..7] = key
        assert frame[15:21] == b"K1K1K1"

    def test_decode_0x0301(self):
        from integration.wsl_closed_loop.a5_codec import (
            encode_key_verification,
            decode_0x0301,
        )

        frame = encode_key_verification(
            radar_cmd=42,
            key_bytes=b"XYZ789",
            sender_id=0x0009,
        )
        decoded = decode_0x0301(frame)
        assert decoded["cmd_id"] == 0x0301
        assert decoded["data_cmd_id"] == 0x0121
        assert decoded["sender_id"] == 0x0009
        assert decoded["receiver_id"] == 0x8080
        assert decoded["radar_cmd"] == 42
        assert decoded["password_type"] == 2
        assert decoded["key"] == b"XYZ789"

    def test_key_verification_round_trip(self):
        from integration.wsl_closed_loop.a5_codec import (
            encode_key_verification,
            decode_0x0301,
        )

        for radar_cmd in (1, 100, 255):
            for key in (b"AAAAAA", b"123456", b"Z9Z9Z9"):
                frame = encode_key_verification(
                    radar_cmd=radar_cmd,
                    key_bytes=key,
                    sender_id=0x0071,
                )
                decoded = decode_0x0301(frame)
                assert decoded["radar_cmd"] == radar_cmd
                assert decoded["password_type"] == 2
                assert decoded["key"] == key


class TestFaultBuilders:
    """Fault injection helpers for testing error recovery."""

    def test_corrupt_crc8(self):
        from integration.wsl_closed_loop.a5_codec import (
            encode_game_state,
            corrupt_crc8,
            crc8_verify,
        )

        frame = encode_game_state(
            {"game_type": 1, "game_progress": 4, "stage_remain_time": 0, "sync_timestamp": 0}
        )
        corrupted = corrupt_crc8(frame)
        assert corrupted != frame
        # The CRC8 in the header should now be wrong
        header = corrupted[:5]
        assert not crc8_verify(header)

    def test_corrupt_crc16(self):
        from integration.wsl_closed_loop.a5_codec import (
            encode_game_state,
            corrupt_crc16,
            crc16_verify,
        )

        frame = encode_game_state(
            {"game_type": 1, "game_progress": 4, "stage_remain_time": 0, "sync_timestamp": 0}
        )
        corrupted = corrupt_crc16(frame)
        assert corrupted != frame
        assert not crc16_verify(corrupted)

    def test_truncate_frame(self):
        from integration.wsl_closed_loop.a5_codec import (
            encode_game_state,
            truncate_frame,
        )

        frame = encode_game_state(
            {"game_type": 1, "game_progress": 4, "stage_remain_time": 0, "sync_timestamp": 0}
        )
        truncated = truncate_frame(frame, new_len=5)
        assert len(truncated) == 5
        assert truncated == frame[:5]

    def test_add_noise_prefix(self):
        from integration.wsl_closed_loop.a5_codec import (
            encode_game_state,
            add_noise_prefix,
        )

        frame = encode_game_state(
            {"game_type": 1, "game_progress": 4, "stage_remain_time": 0, "sync_timestamp": 0}
        )
        noise = b"\xFF\xFE\xFD"
        noisy = add_noise_prefix(frame, noise)
        assert len(noisy) == len(noise) + len(frame)
        assert noisy[:3] == noise
        assert noisy[3:] == frame

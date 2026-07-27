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

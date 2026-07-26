#include <gtest/gtest.h>
#include <cstdint>
#include <vector>

#include "robot_referee/FrameStreamParser.hpp"
#include "robot_referee/CRC.hpp"
#include "robot_referee/RefereeProtocol.hpp"

// =============================================================================
// Helper: build a valid complete frame with known data_length and cmd_id.
// Data bytes are filled with 0x00; CRC8 and CRC16 are appended.
// This produces a frame the real parser should accept.
// =============================================================================
static std::vector<uint8_t> build_valid_frame(uint16_t data_length, uint16_t cmd_id)
{
    size_t total = FRAME_SIZE(data_length);
    std::vector<uint8_t> frame(total, 0x00);

    frame[SOF_OFFSET] = 0xA5;

    // data_length little-endian at offset 1-2
    frame[DATA_LENGTH_OFFSET]     = static_cast<uint8_t>(data_length & 0xFF);
    frame[DATA_LENGTH_OFFSET + 1] = static_cast<uint8_t>((data_length >> 8) & 0xFF);

    // seq at offset 3 (stays 0x00)

    // Append CRC8 — covers the 5-byte header (byte 0-3, CRC8 placed at byte 4)
    Append_CRC8_Check_Sum(frame.data(), CRC8_OFFSET + 1);

    // cmd_id little-endian at offset 5-6
    frame[CMDID_OFFSET]     = static_cast<uint8_t>(cmd_id & 0xFF);
    frame[CMDID_OFFSET + 1] = static_cast<uint8_t>((cmd_id >> 8) & 0xFF);

    // data area (offset 7 onward) stays 0x00

    // Append CRC16 — covers the full frame (total bytes)
    Append_CRC16_Check_Sum(frame.data(), static_cast<uint32_t>(total));

    return frame;
}

// =============================================================================
// Test cases
// =============================================================================

// -----------------------------------------------------------------------------
// 1. valid_single_frame
//     One valid complete frame → push returns vector of size 1, and the
//     extracted frame matches the input frame exactly.
// -----------------------------------------------------------------------------
TEST(FrameStreamParserTest, valid_single_frame)
{
    FrameStreamParser parser;
    auto valid_frame = build_valid_frame(3, 0x0001);

    auto result = parser.push(valid_frame);

    EXPECT_EQ(result.size(), 1U);
    if (result.size() == 1U) {
        EXPECT_EQ(result.at(0), valid_frame);
    }
}

// -----------------------------------------------------------------------------
// 2. valid_adjacent_frames
//     Two valid frames back-to-back in a single push → returns vector of
//     size 2.  Each extracted frame matches its corresponding input.
// -----------------------------------------------------------------------------
TEST(FrameStreamParserTest, valid_adjacent_frames)
{
    FrameStreamParser parser;
    auto frame_a = build_valid_frame(3, 0x0001);
    auto frame_b = build_valid_frame(5, 0x0201);

    std::vector<uint8_t> concatenated;
    concatenated.insert(concatenated.end(), frame_a.begin(), frame_a.end());
    concatenated.insert(concatenated.end(), frame_b.begin(), frame_b.end());

    auto result = parser.push(concatenated);

    EXPECT_EQ(result.size(), 2U);
    if (result.size() >= 1U) {
        EXPECT_EQ(result.at(0), frame_a);
    }
    if (result.size() >= 2U) {
        EXPECT_EQ(result.at(1), frame_b);
    }
}

// -----------------------------------------------------------------------------
// 3. crc8_corrupted
//     Valid frame with the CRC8 header byte flipped → push returns empty.
//     The parser must not extract a frame with a corrupt header checksum.
// -----------------------------------------------------------------------------
TEST(FrameStreamParserTest, crc8_corrupted)
{
    FrameStreamParser parser;
    auto frame = build_valid_frame(3, 0x0001);

    // Flip a bit in the CRC8 byte (position 4).
    frame[CRC8_OFFSET] ^= 0x01;

    auto result = parser.push(frame);
    EXPECT_TRUE(result.empty());
}

// -----------------------------------------------------------------------------
// 4. crc16_corrupted
//     Valid frame with the CRC16 tail byte flipped → push returns empty.
//     The parser must not extract a frame with a corrupt tail checksum.
// -----------------------------------------------------------------------------
TEST(FrameStreamParserTest, crc16_corrupted)
{
    FrameStreamParser parser;
    auto frame = build_valid_frame(3, 0x0001);

    // Flip a bit in the last byte of the frame (CRC16 high byte).
    frame.back() ^= 0x01;

    auto result = parser.push(frame);
    EXPECT_TRUE(result.empty());
}

// -----------------------------------------------------------------------------
// 5. truncated_frame
//     Only the first 4 bytes of a valid frame are pushed (less than the 5-byte
//     header) → push returns empty AND buffered_bytes() returns 4.
// -----------------------------------------------------------------------------
TEST(FrameStreamParserTest, truncated_frame)
{
    FrameStreamParser parser;
    auto valid_frame = build_valid_frame(3, 0x0001);

    std::vector<uint8_t> partial(valid_frame.begin(), valid_frame.begin() + 4);

    auto result = parser.push(partial);
    EXPECT_TRUE(result.empty());
    EXPECT_EQ(parser.buffered_bytes(), 4U);
}

// -----------------------------------------------------------------------------
// 6. declared_length_exceeds_max
//     Header claims data_length > PROTOCOL_MAX_DATA_LENGTH (128).  CRC8
//     passes but the declared length is rejected → push returns empty.
// -----------------------------------------------------------------------------
TEST(FrameStreamParserTest, declared_length_exceeds_max)
{
    FrameStreamParser parser;

    // Build a frame whose data_length exceeds the protocol maximum.
    // We need enough bytes for CRC8 to be verified on the 5-byte header;
    // the large data_length causes rejection before CRC16 is checked.
    uint16_t oversized = PROTOCOL_MAX_DATA_LENGTH + 50;  // 178
    auto frame = build_valid_frame(oversized, 0x0001);

    auto result = parser.push(frame);
    EXPECT_TRUE(result.empty());
}

// -----------------------------------------------------------------------------
// 7. leading_noise_then_valid
//     Random bytes (none equal to SOF 0xA5) precede a valid frame.
//     The parser should skip the noise, find and extract the valid frame.
// -----------------------------------------------------------------------------
TEST(FrameStreamParserTest, leading_noise_then_valid)
{
    FrameStreamParser parser;
    auto valid_frame = build_valid_frame(3, 0x0001);

    // Noise bytes — explicitly avoid 0xA5 so the parser doesn't false-trigger.
    std::vector<uint8_t> noise = {0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08};

    std::vector<uint8_t> input(noise);
    input.insert(input.end(), valid_frame.begin(), valid_frame.end());

    auto result = parser.push(input);

    EXPECT_EQ(result.size(), 1U);
    if (result.size() == 1U) {
        EXPECT_EQ(result.at(0), valid_frame);
    }
}

// -----------------------------------------------------------------------------
// 8. crc16_corrupted_with_0xA5_in_payload
//     Frame has valid CRC8, invalid CRC16, and a 0xA5 byte inside the
//     payload.  The parser must advance past the rejected frame byte-by-byte
//     and NOT falsely re-sync at the payload 0xA5 — push returns empty.
// -----------------------------------------------------------------------------
TEST(FrameStreamParserTest, crc16_corrupted_with_0xA5_in_payload)
{
    FrameStreamParser parser;

    // Build a valid frame with enough payload to hold a 0xA5
    uint16_t data_length = 8;
    uint16_t cmd_id = 0x0001;
    auto frame = build_valid_frame(data_length, cmd_id);

    // Plant a 0xA5 byte inside the payload — CRC8 on the header remains
    // valid while CRC16 becomes invalid (stale checksum over old zeros).
    frame[DATA_OFFSET] = 0xA5;

    auto result = parser.push(frame);

    // Parser must not extract a false frame triggered by the payload 0xA5
    EXPECT_TRUE(result.empty());
}

TEST(FrameStreamParserTest, cross_boundary_frame)
{
    FrameStreamParser parser;
    auto valid_frame = build_valid_frame(3, 0x0001);

    std::size_t split_point = valid_frame.size() / 2;
    std::vector<uint8_t> first_half(valid_frame.begin(),
                                     valid_frame.begin() + split_point);
    std::vector<uint8_t> second_half(valid_frame.begin() + split_point,
                                      valid_frame.end());

    auto result1 = parser.push(first_half);
    EXPECT_TRUE(result1.empty());
    EXPECT_EQ(parser.buffered_bytes(), split_point);

    auto result2 = parser.push(second_half);
    EXPECT_EQ(result2.size(), 1U);
    if (result2.size() == 1U) {
        EXPECT_EQ(result2.at(0), valid_frame);
    }
    EXPECT_EQ(parser.buffered_bytes(), 0U);
}

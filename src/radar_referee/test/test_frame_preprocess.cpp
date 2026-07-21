#include <gtest/gtest.h>
#include <vector>
#include <cstdint>

#include "robot_referee/SendReceive.hpp"
#include "robot_referee/RefereeProtocol.hpp"
#include "robot_referee/CRC.hpp"

// =============================================================================
// Helper: build a complete frame with valid CRC8 and CRC16.
//
// Frame structure:
//   [SOF(0xA5)][data_length(2B LE)][seq][CRC8][cmd_id(2B LE)][payload...][CRC16(2B)]
//
// CRC8 covers the 5-byte header (SOF + data_length + seq), result at CRC8_OFFSET (4).
// CRC16 covers the entire frame except the last 2 bytes, result in the last 2 bytes.
//
// framePreProcess first verifies CRC8 on the header, then parses data_length
// and cmd_id, then verifies CRC16 on FRAME_SIZE(data_length) bytes.
// =============================================================================
static std::vector<uint8_t> buildValidFrame(uint16_t data_length, uint16_t cmd_id)
{
    size_t total = FRAME_SIZE(data_length);
    std::vector<uint8_t> frame(total, 0x00);

    frame[SOF_OFFSET] = 0xA5;

    // data_length little-endian at offset 1-2
    frame[DATA_LENGTH_OFFSET]     = static_cast<uint8_t>(data_length & 0xFF);
    frame[DATA_LENGTH_OFFSET + 1] = static_cast<uint8_t>((data_length >> 8) & 0xFF);

    // seq at offset 3 stays 0x00

    // Append CRC8 — covers the 5-byte header (bytes 0-3, CRC8 result at byte 4)
    Append_CRC8_Check_Sum(frame.data(), CRC8_OFFSET + 1);

    // cmd_id little-endian at offset 5-6
    frame[CMDID_OFFSET]     = static_cast<uint8_t>(cmd_id & 0xFF);
    frame[CMDID_OFFSET + 1] = static_cast<uint8_t>((cmd_id >> 8) & 0xFF);

    // payload at offset 7 stays 0x00

    // Append CRC16 — covers the full frame (total bytes)
    Append_CRC16_Check_Sum(frame.data(), static_cast<uint32_t>(total));

    return frame;
}

// =============================================================================
// Test cases
// =============================================================================

// -----------------------------------------------------------------------------
// 1. validFramePasses — CRC8 and CRC16 both correct
// -----------------------------------------------------------------------------
TEST(FramePreProcessTest, validFramePasses)
{
    auto frame = buildValidFrame(3, 0x0001);

    uint16_t data_length = 0;
    uint16_t cmd_id = 0;

    bool result = framePreProcess(frame, data_length, cmd_id);

    EXPECT_TRUE(result);
    EXPECT_EQ(data_length, 3u);
    EXPECT_EQ(cmd_id, 0x0001u);
}

// -----------------------------------------------------------------------------
// 2. crc8Failure — valid CRC16 but corrupted CRC8 → returns false
// -----------------------------------------------------------------------------
TEST(FramePreProcessTest, crc8Failure)
{
    auto frame = buildValidFrame(3, 0x0001);

    // Corrupt the CRC8 byte at offset 4
    frame[CRC8_OFFSET] ^= 0x01;

    uint16_t data_length = 0;
    uint16_t cmd_id = 0;

    bool result = framePreProcess(frame, data_length, cmd_id);

    EXPECT_FALSE(result);
}

// -----------------------------------------------------------------------------
// 3. crc16Failure — valid CRC8 but corrupted CRC16 → returns false
// -----------------------------------------------------------------------------
TEST(FramePreProcessTest, crc16Failure)
{
    auto frame = buildValidFrame(3, 0x0001);

    // Corrupt the last byte of the frame (CRC16 high byte)
    frame.back() ^= 0x01;

    uint16_t data_length = 0;
    uint16_t cmd_id = 0;

    bool result = framePreProcess(frame, data_length, cmd_id);

    EXPECT_FALSE(result);
}

// -----------------------------------------------------------------------------
// 4. BONUS — buffer smaller than FRAME_HEADER_SIZE (5 bytes) → returns false
// -----------------------------------------------------------------------------
TEST(FramePreProcessTest, bufferTooSmall)
{
    std::vector<uint8_t> tiny(4, 0x00);  // < 5 bytes

    uint16_t data_length = 0;
    uint16_t cmd_id = 0;

    bool result = framePreProcess(tiny, data_length, cmd_id);

    EXPECT_FALSE(result);
}

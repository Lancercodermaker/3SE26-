#include <gtest/gtest.h>
#include <vector>
#include <cstdint>
#include <string>
#include <variant>

#include "robot_referee/SendReceive.hpp"
#include "robot_referee/RefereeProtocol.hpp"

// =============================================================================
// Helper: build a buffer with SOF + data_length + seq + CRC8(0) + cmd_id + payload + CRC16(0).
//
// cmdProcess reads cmd_id from CMDID_OFFSET (5) and payload from DATA_OFFSET (7)
// to buffer.size() - FRAME_TAIL_SIZE (2). CRC values are unused by cmdProcess.
//
// Frame structure:
//   [SOF][data_length LE][seq][CRC8][cmd_id LE][payload...][CRC16 LE]
//     0     1    2      3    4     5    6      7  ...  end-2  end-1
// =============================================================================
static std::vector<uint8_t> makeFrame(uint16_t cmd_id, const std::vector<uint8_t>& payload)
{
    uint16_t data_len = static_cast<uint16_t>(payload.size());
    size_t frame_size = FRAME_SIZE(data_len);
    std::vector<uint8_t> buf(frame_size, 0);

    buf[SOF_OFFSET] = 0xA5;
    buf[DATA_LENGTH_OFFSET]     = static_cast<uint8_t>(data_len & 0xFF);
    buf[DATA_LENGTH_OFFSET + 1] = static_cast<uint8_t>((data_len >> 8) & 0xFF);
    // seq at offset 3 stays 0
    // CRC8 at offset 4 stays 0
    buf[CMDID_OFFSET]     = static_cast<uint8_t>(cmd_id & 0xFF);
    buf[CMDID_OFFSET + 1] = static_cast<uint8_t>((cmd_id >> 8) & 0xFF);

    if (!payload.empty())
    {
        std::copy(payload.begin(), payload.end(), buf.begin() + DATA_OFFSET);
    }

    return buf;
}

// =============================================================================
// Helper: extract string from CmdData variant (if it holds a string).
// =============================================================================
static std::string getErrorString(const CmdData& data)
{
    const auto* err = std::get_if<std::string>(&data);
    return err ? *err : "";
}

// =============================================================================
// Test cases
// =============================================================================

// -----------------------------------------------------------------------------
// 1. GAME_STATE_ID with correct 11-byte payload
// -----------------------------------------------------------------------------
TEST(CmdProcessTest, gameStateCorrectSize)
{
    std::vector<uint8_t> payload(11, 0x00);
    payload[0] = 0x12;  // game_progress=1, game_type=2
    auto frame = makeFrame(GAME_STATE_ID, payload);

    CmdData result = cmdProcess(frame);

    auto* data = std::get_if<game_state_t>(&result);
    ASSERT_NE(data, nullptr);
    EXPECT_EQ(data->game_type, 2u);       // lower 4 bits of 0x12
    EXPECT_EQ(data->game_progress, 1u);   // upper 4 bits of 0x12
}

// -----------------------------------------------------------------------------
// 2. GAME_STATE_ID with wrong payload size → error string
// -----------------------------------------------------------------------------
TEST(CmdProcessTest, gameStateWrongSize)
{
    std::vector<uint8_t> payload(5, 0x00);  // 5 != 11
    auto frame = makeFrame(GAME_STATE_ID, payload);

    CmdData result = cmdProcess(frame);

    EXPECT_TRUE(std::holds_alternative<std::string>(result));
    EXPECT_EQ(getErrorString(result), "Buffer size error for GAME_STATE_ID");
}

// -----------------------------------------------------------------------------
// 3. ROBOT_STATUS_ID with correct 13-byte payload
// -----------------------------------------------------------------------------
TEST(CmdProcessTest, robotStatusCorrectSize)
{
    std::vector<uint8_t> payload(13, 0x00);
    payload[0] = 0x07;  // robot_id = 7 (红方哨兵)
    auto frame = makeFrame(ROBOT_STATUS_ID, payload);

    CmdData result = cmdProcess(frame);

    auto* data = std::get_if<robot_status_t>(&result);
    ASSERT_NE(data, nullptr);
    EXPECT_EQ(data->robot_id, 7u);
}

// -----------------------------------------------------------------------------
// 4. ROBOT_STATUS_ID with wrong payload size → error string
// -----------------------------------------------------------------------------
TEST(CmdProcessTest, robotStatusWrongSize)
{
    std::vector<uint8_t> payload(3, 0x00);  // 3 != 13
    auto frame = makeFrame(ROBOT_STATUS_ID, payload);

    CmdData result = cmdProcess(frame);

    EXPECT_TRUE(std::holds_alternative<std::string>(result));
    EXPECT_EQ(getErrorString(result), "Buffer size error for ROBOT_STATUS_ID");
}

// -----------------------------------------------------------------------------
// 5. RADAR_MARK_DATA_ID with correct 2-byte payload
// -----------------------------------------------------------------------------
TEST(CmdProcessTest, radarMarkDataCorrectSize)
{
    std::vector<uint8_t> payload(2, 0x00);
    payload[0] = 0x42;
    payload[1] = 0x01;  // LE: mark_progress = 0x0142 = 322
    auto frame = makeFrame(RADAR_MARK_DATA_ID, payload);

    CmdData result = cmdProcess(frame);

    auto* data = std::get_if<radar_mark_data_t>(&result);
    ASSERT_NE(data, nullptr);
    EXPECT_EQ(data->mark_progress, 0x0142u);
}

// -----------------------------------------------------------------------------
// 6. RADAR_MARK_DATA_ID with wrong payload size → error string
// -----------------------------------------------------------------------------
TEST(CmdProcessTest, radarMarkDataWrongSize)
{
    std::vector<uint8_t> payload(5, 0x00);  // 5 != 2
    auto frame = makeFrame(RADAR_MARK_DATA_ID, payload);

    CmdData result = cmdProcess(frame);

    EXPECT_TRUE(std::holds_alternative<std::string>(result));
    EXPECT_EQ(getErrorString(result), "Buffer size error for RADAR_MARK_DATA_ID");
}

// -----------------------------------------------------------------------------
// 7. RADAR_INFO_ID with correct 1-byte payload
// -----------------------------------------------------------------------------
TEST(CmdProcessTest, radarInfoCorrectSize)
{
    std::vector<uint8_t> payload{0xAB};
    auto frame = makeFrame(RADAR_INFO_ID, payload);

    CmdData result = cmdProcess(frame);

    auto* data = std::get_if<radar_info_t>(&result);
    ASSERT_NE(data, nullptr);
    EXPECT_EQ(data->radar_info, 0xAB);
}

// -----------------------------------------------------------------------------
// 8. RADAR_INFO_ID with wrong payload size → error string
// -----------------------------------------------------------------------------
TEST(CmdProcessTest, radarInfoWrongSize)
{
    std::vector<uint8_t> payload(3, 0x00);  // 3 != 1
    auto frame = makeFrame(RADAR_INFO_ID, payload);

    CmdData result = cmdProcess(frame);

    EXPECT_TRUE(std::holds_alternative<std::string>(result));
    EXPECT_EQ(getErrorString(result), "Buffer size error for RADAR_MARK_DATA_ID");
    // NOTE: bug in original code returns "RADAR_MARK_DATA_ID" for RADAR_INFO_ID mismatch
}

// -----------------------------------------------------------------------------
// 9. Unknown cmd_id → error string
// -----------------------------------------------------------------------------
TEST(CmdProcessTest, unknownCmdId)
{
    const uint16_t unknown_id = 0xFFFF;
    std::vector<uint8_t> payload(8, 0x00);
    auto frame = makeFrame(unknown_id, payload);

    CmdData result = cmdProcess(frame);

    EXPECT_TRUE(std::holds_alternative<std::string>(result));
    EXPECT_EQ(getErrorString(result), "Unknown cmd_id");
}

// -----------------------------------------------------------------------------
// 10. Buffer too small (<= DATA_OFFSET) → error string
// -----------------------------------------------------------------------------
TEST(CmdProcessTest, bufferTooSmall)
{
    std::vector<uint8_t> tinyFrame(7, 0x00);  // size == DATA_OFFSET

    CmdData result = cmdProcess(tinyFrame);

    EXPECT_TRUE(std::holds_alternative<std::string>(result));
    EXPECT_EQ(getErrorString(result), "cmdProcess: Buffer size too small");
}

// -----------------------------------------------------------------------------
// 11. Empty payload (0-byte) — should not crash, returns error string
// -----------------------------------------------------------------------------
TEST(CmdProcessTest, emptyPayload)
{
    // 0-byte payload → FRAME_SIZE(0) = 9, dataBuffer.size() = 0
    auto frame = makeFrame(GAME_STATE_ID, {});  // empty payload

    CmdData result = cmdProcess(frame);

    // 0 != 11 → returns error string (graceful, no crash)
    EXPECT_TRUE(std::holds_alternative<std::string>(result));
    EXPECT_EQ(getErrorString(result), "Buffer size error for GAME_STATE_ID");
}

// -----------------------------------------------------------------------------
// 12. Verify parsed game_state_t field values
// -----------------------------------------------------------------------------
TEST(CmdProcessTest, gameStateCorrectSizeVerifyParsed)
{
    // Build a payload with known values:
    // byte[0]: matchInfo = (game_progress << 4) | game_type
    //   game_progress = 4 ("比赛中"), game_type = 1 ("RoboMaster")
    //   → matchInfo = (4 << 4) | 1 = 0x41
    // bytes[1..2]: stage_remain_time = 120 (LE: 0x78, 0x00)
    // bytes[3..10]: SyncTimeStamp = 1 (LE)
    std::vector<uint8_t> payload(11, 0x00);
    payload[0] = 0x41;  // game_progress=4, game_type=1
    payload[1] = 0x78;   // stage_remain_time low byte = 120
    payload[2] = 0x00;   // stage_remain_time high byte = 0
    payload[3] = 0x01;   // SyncTimeStamp byte 0

    auto frame = makeFrame(GAME_STATE_ID, payload);

    CmdData result = cmdProcess(frame);

    auto* data = std::get_if<game_state_t>(&result);
    ASSERT_NE(data, nullptr);
    EXPECT_EQ(data->game_type, 1u);
    EXPECT_EQ(data->game_progress, 4u);
    EXPECT_EQ(data->stage_remain_time, 120u);
    EXPECT_EQ(data->SyncTimeStamp, 1u);
}

// -----------------------------------------------------------------------------
// 13. Verify radar_info_t value passes through correctly
// -----------------------------------------------------------------------------
TEST(CmdProcessTest, radarInfoCorrectSizeVerifyParsed)
{
    std::vector<uint8_t> payload{0x7F};
    auto frame = makeFrame(RADAR_INFO_ID, payload);

    CmdData result = cmdProcess(frame);

    auto* data = std::get_if<radar_info_t>(&result);
    ASSERT_NE(data, nullptr);
    EXPECT_EQ(data->radar_info, 0x7F);
}

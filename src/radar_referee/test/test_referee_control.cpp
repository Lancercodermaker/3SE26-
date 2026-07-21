#include <gtest/gtest.h>

#include <chrono>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

#include "rclcpp/rclcpp.hpp"
#include "robot_referee/RefereeControl.hpp"
#include "robot_referee/RefereeProtocol.hpp"
#include "robot_referee/JamKeyTransaction.hpp"
#include "sdr_receiver/msg/jam_code.hpp"
#include "sdr_receiver/msg/radar_wireless_frame.hpp"
#include "sdr_receiver/msg/radar_context.hpp"
#include "vision_interface/msg/match_info.hpp"

// =============================================================================
// Test Fixture
// =============================================================================

class RefereeControlTest : public ::testing::Test
{
protected:
    void SetUp() override
    {
        if (!rclcpp::ok())
        {
            rclcpp::init(0, nullptr);
        }
        // protocol_only=true skips vision_interface subscriptions in refereeInit
        // We deliberately do NOT call refereeInit() to avoid serial port access
        controller_ = std::make_shared<RefereeControl>(true);

        // Initialize members that normally get set in refereeInit()
        controller_->_jam_level = 1;
        controller_->_self_ID = 109;
        controller_->_game_progress = 0;
        controller_->_stage_remain_time = 0;
        controller_->_radar_info_raw = 0;
        controller_->_key_mutable = true;

        // Create publisher that radar_info processing needs (normally done in
        // refereeInit when protocol_only=false; null otherwise).
        controller_->_matchInfo_Pub =
            controller_->create_publisher<vision_interface::msg::MatchInfo>(
                "/match_info", 10);
    }

    void TearDown() override
    {
        controller_.reset();
    }

    /// Build a minimal frame buffer suitable for feeding into _frameBuffer
    /// and then calling executeCommand() via cmdProcess.
    /// The frame is structurally correct (offsets, SOF) but CRC fields are
    /// zeroed — cmdProcess does NOT validate CRC, so this is sufficient.
    static std::vector<uint8_t> buildTestFrame(uint16_t cmd_id,
                                               const std::vector<uint8_t>& payload)
    {
        uint16_t data_len = static_cast<uint16_t>(payload.size());
        size_t frame_size = FRAME_SIZE(data_len);
        std::vector<uint8_t> buffer(frame_size, 0);

        buffer[SOF_OFFSET] = 0xA5;                                // SOF
        buffer[DATA_LENGTH_OFFSET] = data_len & 0xFF;             // data_length LO
        buffer[DATA_LENGTH_OFFSET + 1] = (data_len >> 8) & 0xFF; // data_length HI
        // seq at offset 3 stays 0
        // CRC8 at offset 4 stays 0 — not validated by cmdProcess
        buffer[CMDID_OFFSET] = cmd_id & 0xFF;                     // cmd_id LO
        buffer[CMDID_OFFSET + 1] = (cmd_id >> 8) & 0xFF;         // cmd_id HI
        if (!payload.empty())
        {
            std::copy(payload.begin(), payload.end(),
                      buffer.begin() + DATA_OFFSET);
        }
        // CRC16 tail stays 0 — not validated by cmdProcess
        return buffer;
    }

    std::shared_ptr<RefereeControl> controller_;
};

// =============================================================================
// A) wirelessKeyCallback() — 3 branches → 4 tests
// =============================================================================

// --- Valid 6-byte key accepted -----------------------------------------------
TEST_F(RefereeControlTest, keyCallbackValidKeyAccepted)
{
    auto msg = std::make_shared<sdr_receiver::msg::JamCode>();
    msg->valid = true;
    msg->command_id = 0x0A06;
    msg->level = 1;
    msg->key = {0x61, 0x62, 0x63, 0x64, 0x65, 0x66}; // "abcdef"
    msg->key_mutable = true;

    // First call: unique (level=1, key="abcdef") → begin() should return value
    EXPECT_NO_THROW(controller_->wirelessKeyCallback(msg));

    // Verify _jamTx is armed
    EXPECT_TRUE(controller_->_jamTx.pending());
}

// --- Valid 6-byte key rejected (cooldown / duplicate) ------------------------
TEST_F(RefereeControlTest, keyCallbackValidKeyRejected)
{
    auto msg = std::make_shared<sdr_receiver::msg::JamCode>();
    msg->valid = true;
    msg->command_id = 0x0A06;
    msg->level = 1;
    msg->key = {0x61, 0x62, 0x63, 0x64, 0x65, 0x66}; // "abcdef"
    msg->key_mutable = true;

    // First call: accepted
    EXPECT_NO_THROW(controller_->wirelessKeyCallback(msg));

    // Second call: same (level, key) within cooldown → begin() returns nullopt
    EXPECT_NO_THROW(controller_->wirelessKeyCallback(msg));
}

// --- Non-alphanumeric 6-byte key → rejected by JamKeyTransaction -----------
// (key.size() == 6 is always true for std::array<uint8_t,6>;
//  this exercises the begin()-returns-nullopt path via validation rejection)
TEST_F(RefereeControlTest, keyCallbackInvalidKeySize)
{
    auto msg = std::make_shared<sdr_receiver::msg::JamCode>();
    msg->valid = true;
    msg->command_id = 0x0A06;
    msg->level = 1;
    msg->key = {0x21, 0x40, 0x23, 0x24, 0x25, 0x5E}; // "!@#$%^"
    msg->key_mutable = true;

    EXPECT_NO_THROW(controller_->wirelessKeyCallback(msg));
    // _jamTx should NOT be armed (begin rejected non-alphanumeric)
    EXPECT_FALSE(controller_->_jamTx.pending());
}

// --- Key not valid -----------------------------------------------------------
TEST_F(RefereeControlTest, keyCallbackKeyNotValid)
{
    auto msg = std::make_shared<sdr_receiver::msg::JamCode>();
    msg->valid = false;                      // key explicitly invalid
    msg->command_id = 0x0A06;
    msg->level = 1;
    msg->key = {0x61, 0x62, 0x63, 0x64, 0x65, 0x66}; // 6 bytes
    msg->key_mutable = true;

    EXPECT_NO_THROW(controller_->wirelessKeyCallback(msg));
    // _jamTx should remain idle
    EXPECT_FALSE(controller_->_jamTx.pending());
}

// =============================================================================
// B) sendKey() — 2 branches → 2 tests
// =============================================================================

// --- No armed output → early return, no crash --------------------------------
TEST_F(RefereeControlTest, sendKeyWhenNoArmedOutput)
{
    // _jamTx is not armed → armed_output() returns nullopt → sendKey returns
    EXPECT_NO_THROW(controller_->sendKey());
    EXPECT_FALSE(controller_->_jamTx.pending());
}

// --- Armed output present → builds frame, attempts serial write --------------
TEST_F(RefereeControlTest, sendKeyWhenArmedOutputPresent)
{
    using Clock = std::chrono::steady_clock;

    // Arm the transaction directly
    auto t0 = Clock::now();
    auto armed = controller_->_jamTx.begin(controller_->_jam_level, "abcdef", t0);
    ASSERT_TRUE(armed.has_value());
    ASSERT_TRUE(controller_->_jamTx.armed_output().has_value());

    // sendKey() will: (a) consume armed_output → call sendFrame() → boost::asio::write
    // Since no serial port is open, write() throws.
    // The test verifies we reach the armed_output branch without segfault.
    EXPECT_ANY_THROW(controller_->sendKey());
}

// =============================================================================
// C) wirelessFrameCallback() — 4 branches → 4 tests
// =============================================================================

// --- CRC failure triggers warning + early return -----------------------------
TEST_F(RefereeControlTest, frameCallbackCrcFailure)
{
    auto msg = std::make_shared<sdr_receiver::msg::RadarWirelessFrame>();
    msg->cmd_id = 0x0A01;
    msg->crc8_ok = false;
    msg->crc16_ok = true;
    msg->payload_raw = std::vector<uint8_t>(24, 0);
    msg->source_target = "test";
    msg->team = "red";

    EXPECT_NO_THROW(controller_->wirelessFrameCallback(msg));
}

// --- Both CRC ok + cmd_id=0x0A01 → processWirelessPosition -------------------
TEST_F(RefereeControlTest, frameCallbackPositionDispatch)
{
    auto msg = std::make_shared<sdr_receiver::msg::RadarWirelessFrame>();
    msg->cmd_id = 0x0A01;
    msg->crc8_ok = true;
    msg->crc16_ok = true;
    // 24 bytes = 6 robots × 4 bytes (x, y as uint16_t LE pairs)
    msg->payload_raw = std::vector<uint8_t>(24, 0x42);
    msg->source_target = "test";
    msg->team = "red";

    EXPECT_NO_THROW(controller_->wirelessFrameCallback(msg));
}

// --- Both CRC ok + cmd_id=0x0A02 → processWirelessHp -------------------------
TEST_F(RefereeControlTest, frameCallbackHpDispatch)
{
    auto msg = std::make_shared<sdr_receiver::msg::RadarWirelessFrame>();
    msg->cmd_id = 0x0A02;
    msg->crc8_ok = true;
    msg->crc16_ok = true;
    // 12 bytes = 5 robots × 2 bytes HP + 2 reserved
    msg->payload_raw = std::vector<uint8_t>(12, 0xC8);  // 200 HP each
    msg->source_target = "test";
    msg->team = "red";

    EXPECT_NO_THROW(controller_->wirelessFrameCallback(msg));
}

// --- Both CRC ok + unknown cmd_id → info log, no crash -----------------------
TEST_F(RefereeControlTest, frameCallbackUnknownCmdId)
{
    auto msg = std::make_shared<sdr_receiver::msg::RadarWirelessFrame>();
    msg->cmd_id = 0xFFFF;
    msg->crc8_ok = true;
    msg->crc16_ok = true;
    msg->payload_raw = {0x01, 0x02, 0x03};
    msg->source_target = "test";
    msg->team = "red";

    EXPECT_NO_THROW(controller_->wirelessFrameCallback(msg));
}

// =============================================================================
// D) publishRadarContext() — 2 branches → 2 tests
// =============================================================================

TEST_F(RefereeControlTest, publishRadarContextDuringMatch)
{
    controller_->_game_progress = 4;        // match in progress
    controller_->_stage_remain_time = 300;  // 5 minutes remaining
    controller_->_self_ID = 109;
    controller_->_radar_info_raw = 0x42;
    controller_->_jam_level = 2;
    controller_->_key_mutable = false;

    EXPECT_NO_THROW(controller_->publishRadarContext());
    // The publishRadarContext calls _radarContextPub->publish(msg).
    // Since we can't easily capture published messages without a subscriber,
    // we just verify no crash and that member access paths are exercised.
}

TEST_F(RefereeControlTest, publishRadarContextNotDuringMatch)
{
    controller_->_game_progress = 0;         // not started
    controller_->_stage_remain_time = 0;
    controller_->_self_ID = 9;
    controller_->_radar_info_raw = 0x00;
    controller_->_jam_level = 1;
    controller_->_key_mutable = true;

    EXPECT_NO_THROW(controller_->publishRadarContext());
    // match_time should be -200 (not set from stage_remain_time)
}

// =============================================================================
// E) executeCommand() — 5 cmd_id × 2 (±correct size) + 2 edge = 12 tests
// =============================================================================

// --- GAME_STATE_ID correct size ----------------------------------------------
TEST_F(RefereeControlTest, executeCommandGameStateCorrectSize)
{
    // payload: matchInfo(0x41) + stage_remain_time(2B LE) + SyncTimeStamp(8B) = 11 bytes
    // 0x41 = game_progress=4 (bits 7-4), game_type=1 (bits 3-0)
    std::vector<uint8_t> payload(GAME_STATE_SIZE, 0);
    payload[0] = 0x41;                       // matchInProgress + RoboMaster
    payload[1] = 0x2C;                       // stage_remain_time LO = 300 = 0x012C
    payload[2] = 0x01;                       // stage_remain_time HI

    auto frame = buildTestFrame(GAME_STATE_ID, payload);
    controller_->_frameBuffer = {frame};
    EXPECT_NO_THROW(controller_->executeCommand());

    EXPECT_EQ(controller_->_game_progress, 4);
    EXPECT_EQ(controller_->_stage_remain_time, 300);
}

// --- GAME_STATE_ID wrong size ------------------------------------------------
TEST_F(RefereeControlTest, executeCommandGameStateWrongSize)
{
    std::vector<uint8_t> payload(5, 0); // wrong: should be 11
    auto frame = buildTestFrame(GAME_STATE_ID, payload);
    controller_->_frameBuffer = {frame};
    EXPECT_NO_THROW(controller_->executeCommand());
    // _game_progress should NOT have changed
    EXPECT_EQ(controller_->_game_progress, 0);
}

// --- ROBOT_STATUS_ID correct size --------------------------------------------
TEST_F(RefereeControlTest, executeCommandRobotStatusCorrectSize)
{
    std::vector<uint8_t> payload(ROBOT_STATUS_SIZE, 0);
    payload[0] = 9;                          // robot_id = 9 (red radar)

    auto frame = buildTestFrame(ROBOT_STATUS_ID, payload);
    controller_->_frameBuffer = {frame};
    EXPECT_NO_THROW(controller_->executeCommand());

    EXPECT_EQ(controller_->_self_ID, 9);
}

// --- ROBOT_STATUS_ID wrong size ----------------------------------------------
TEST_F(RefereeControlTest, executeCommandRobotStatusWrongSize)
{
    std::vector<uint8_t> payload(3, 0); // wrong: should be 13
    auto frame = buildTestFrame(ROBOT_STATUS_ID, payload);
    controller_->_frameBuffer = {frame};
    EXPECT_NO_THROW(controller_->executeCommand());
    // _self_ID should NOT have changed
    EXPECT_EQ(controller_->_self_ID, 109);
}

// --- RADAR_MARK_DATA_ID correct size -----------------------------------------
TEST_F(RefereeControlTest, executeCommandRadarMarkDataCorrectSize)
{
    std::vector<uint8_t> payload(RADAR_MARK_DATA_SIZE, 0);
    payload[0] = 0x0F;                       // mark_progress LO
    payload[1] = 0x00;                       // mark_progress HI → mark_progress = 15

    auto frame = buildTestFrame(RADAR_MARK_DATA_ID, payload);
    controller_->_frameBuffer = {frame};

    // _robotList is empty at this point (no refereeInit), but the code accesses
    // _robotList[i] for i in 1..7 which default-constructs entries
    EXPECT_NO_THROW(controller_->executeCommand());

    EXPECT_EQ(controller_->_markProgress, 15);
}

// --- RADAR_MARK_DATA_ID wrong size -------------------------------------------
TEST_F(RefereeControlTest, executeCommandRadarMarkDataWrongSize)
{
    std::vector<uint8_t> payload(5, 0); // wrong: should be 2
    auto frame = buildTestFrame(RADAR_MARK_DATA_ID, payload);
    controller_->_frameBuffer = {frame};
    uint16_t prev_mark = controller_->_markProgress;
    EXPECT_NO_THROW(controller_->executeCommand());
    // _markProgress should NOT have changed
    EXPECT_EQ(controller_->_markProgress, prev_mark);
}

// --- RADAR_INFO_ID correct size ----------------------------------------------
TEST_F(RefereeControlTest, executeCommandRadarInfoCorrectSize)
{
    // radar_info byte:
    //   bits 1-0: vulnerableOpp (0x03 → 3)
    //   bit  2:   isVulnerable flag (0x04 → set)
    //   bits 4-3: jam_level = (radar_info >> 3) & 0x03 → need value 2 here
    //             i.e. bits [4,3] = 0b10 → jam_level = 2
    //   bit  5:   key_mutable (0x20 → mutable)
    // 0x37 = 0b0011_0111: jam_level=2, key_mutable, vul=on, vulnerableOpp=3
    std::vector<uint8_t> payload(RADAR_INFO_SIZE, 0);
    payload[0] = 0x37;
    
    auto frame = buildTestFrame(RADAR_INFO_ID, payload);
    controller_->_frameBuffer = {frame};
    EXPECT_NO_THROW(controller_->executeCommand());

    EXPECT_EQ(controller_->_radar_info_raw, 0x37);
    EXPECT_EQ(controller_->_vulnerableOpp, 0x03);
    EXPECT_EQ(controller_->_jam_level, 2);
    EXPECT_EQ(controller_->_key_mutable, true);
}

// --- RADAR_INFO_ID wrong size ------------------------------------------------
TEST_F(RefereeControlTest, executeCommandRadarInfoWrongSize)
{
    std::vector<uint8_t> payload(3, 0); // wrong: should be 1
    auto frame = buildTestFrame(RADAR_INFO_ID, payload);
    controller_->_frameBuffer = {frame};
    uint8_t prev_raw = controller_->_radar_info_raw;
    EXPECT_NO_THROW(controller_->executeCommand());
    // _radar_info_raw should NOT have changed
    EXPECT_EQ(controller_->_radar_info_raw, prev_raw);
}

// --- Unknown cmd_id ----------------------------------------------------------
TEST_F(RefereeControlTest, executeCommandUnknownCmdId)
{
    std::vector<uint8_t> payload(4, 0xAA);
    uint16_t unknown_cmd = 0xDEAD;
    auto frame = buildTestFrame(unknown_cmd, payload);
    controller_->_frameBuffer = {frame};
    EXPECT_NO_THROW(controller_->executeCommand());
    // State should be unchanged — error string branch silently handled
}

// --- Buffer too small (size <= DATA_OFFSET) ----------------------------------
TEST_F(RefereeControlTest, executeCommandBufferTooSmall)
{
    // Buffer of exactly DATA_OFFSET (7) bytes → cmdProcess returns
    // "cmdProcess: Buffer size too small"
    std::vector<uint8_t> tiny_buffer(DATA_OFFSET, 0);
    tiny_buffer[SOF_OFFSET] = 0xA5;
    // cmd_id at offset 5-6 would be 0 (but buffer is too small for meaningful parse)

    controller_->_frameBuffer = {tiny_buffer};
    EXPECT_NO_THROW(controller_->executeCommand());
    // No crash, error string silently consumed
}

// --- Empty _frameBuffer is a no-op -------------------------------------------
TEST_F(RefereeControlTest, executeCommandEmptyFrameBuffer)
{
    controller_->_frameBuffer.clear();
    uint8_t prev_progress = controller_->_game_progress;
    EXPECT_NO_THROW(controller_->executeCommand());
    EXPECT_EQ(controller_->_game_progress, prev_progress);
}

// --- Multiple frames in buffer -----------------------------------------------
TEST_F(RefereeControlTest, executeCommandMultipleFrames)
{
    // Frame 1: robot_status (correct)
    std::vector<uint8_t> payload1(ROBOT_STATUS_SIZE, 0);
    payload1[0] = 109; // blue radar

    // Frame 2: radar_info (correct)
    std::vector<uint8_t> payload2(RADAR_INFO_SIZE, 0);
    payload2[0] = 0x13; // jam_level=1, key_mutable=true, vulnerableOpp=3

    auto frame1 = buildTestFrame(ROBOT_STATUS_ID, payload1);
    auto frame2 = buildTestFrame(RADAR_INFO_ID, payload2);

    controller_->_frameBuffer = {frame1, frame2};
    EXPECT_NO_THROW(controller_->executeCommand());

    EXPECT_EQ(controller_->_self_ID, 109);
    EXPECT_EQ(controller_->_radar_info_raw, 0x13);
}

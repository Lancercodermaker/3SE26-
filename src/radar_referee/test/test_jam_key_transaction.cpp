#include <gtest/gtest.h>
#include <chrono>
#include <cstdint>
#include <string>

#include "robot_referee/JamKeyTransaction.hpp"

using Clock = std::chrono::steady_clock;
using TimePoint = Clock::time_point;

static constexpr uint8_t  LEVEL1 = 1;
static constexpr uint8_t  LEVEL2 = 2;
static constexpr uint8_t  LEVEL3 = 3;

// ---------------------------------------------------------------------------
// 1. valid_type2_begin
//    begin() with a valid 6-char alphanumeric key must return a JamKeyOutput
//    with password_type == 2, correct field IDs, and 6 key bytes.
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, valid_type2_begin)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    auto out = tx.begin(LEVEL1, "fcYqTC", t0);

    ASSERT_TRUE(out.has_value());
    EXPECT_EQ(out->password_type, 2);
    EXPECT_EQ(out->cmd_id, 0x0301U);
    EXPECT_EQ(out->data_cmd_id, 0x0121U);
    EXPECT_EQ(out->receiver_id, 0x8080U);

    // radar_cmd must be > 0 (monotonic)
    EXPECT_GT(out->radar_cmd, 0);

    // Key bytes
    EXPECT_EQ(out->key_bytes[0], 'f');
    EXPECT_EQ(out->key_bytes[1], 'c');
    EXPECT_EQ(out->key_bytes[2], 'Y');
    EXPECT_EQ(out->key_bytes[3], 'q');
    EXPECT_EQ(out->key_bytes[4], 'T');
    EXPECT_EQ(out->key_bytes[5], 'C');
}

// ---------------------------------------------------------------------------
// 2. reject_empty_key
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, reject_empty_key)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    auto out = tx.begin(LEVEL1, "", t0);
    EXPECT_FALSE(out.has_value());
}

// ---------------------------------------------------------------------------
// 3. reject_short_key
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, reject_short_key)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    auto out = tx.begin(LEVEL1, "abcde", t0);
    EXPECT_FALSE(out.has_value());
}

// ---------------------------------------------------------------------------
// 4. reject_long_key
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, reject_long_key)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    auto out = tx.begin(LEVEL1, "abcdefg", t0);
    EXPECT_FALSE(out.has_value());
}

// ---------------------------------------------------------------------------
// 5. reject_non_alphanumeric
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, reject_non_alphanumeric)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    auto out = tx.begin(LEVEL1, "abc!@#", t0);
    EXPECT_FALSE(out.has_value());
}

// ---------------------------------------------------------------------------
// 6. ten_second_cooldown
//    Same (level, key) pair within 10 s must be rejected; after 11 s it must
//    be accepted again.
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, ten_second_cooldown)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    // First call — must succeed.
    auto out1 = tx.begin(LEVEL1, "fcYqTC", t0);
    ASSERT_TRUE(out1.has_value());

    // 9 seconds later, same level + key — must be rejected.
    TimePoint t1 = t0 + std::chrono::seconds(9);
    auto out2 = tx.begin(LEVEL1, "fcYqTC", t1);
    EXPECT_FALSE(out2.has_value());

    // 11 seconds later, same level + key — must succeed again.
    TimePoint t2 = t0 + std::chrono::seconds(11);
    auto out3 = tx.begin(LEVEL1, "fcYqTC", t2);
    EXPECT_TRUE(out3.has_value());
    if (out3.has_value()) {
        // radar_cmd must have advanced (monotonic).
        EXPECT_GT(out3->radar_cmd, out1->radar_cmd);
    }
}

// ---------------------------------------------------------------------------
// 7. acceptance_only_on_level_rise
//    Accept is only confirmed when a subsequent 0x020E reports a strictly
//    higher jam level.
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, acceptance_only_on_level_rise)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    auto out = tx.begin(LEVEL1, "fcYqTC", t0);
    ASSERT_TRUE(out.has_value());

    // After serial write we are NOT yet accepted.
    bool after_write = tx.on_serial_write();
    EXPECT_FALSE(after_write);

    // Same level via 0x020E — still not accepted.
    TimePoint t2 = t0 + std::chrono::seconds(2);
    bool same_lvl = tx.on_radar_info(LEVEL1, t2);
    EXPECT_FALSE(same_lvl);

    // Level increased — NOW accepted.
    TimePoint t3 = t0 + std::chrono::seconds(3);
    bool lvl_up = tx.on_radar_info(LEVEL2, t3);
    EXPECT_TRUE(lvl_up);
    EXPECT_TRUE(tx.accepted());
}

// ---------------------------------------------------------------------------
// 8. different_level_allowed
//    Different levels are independent — a begin() for level 2 is NOT blocked
//    by a recent begin() for level 1, even within the cooldown window.
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, different_level_allowed)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    auto out1 = tx.begin(LEVEL1, "keyAAA", t0);
    ASSERT_TRUE(out1.has_value());

    // 1 second later, different level — must succeed.
    TimePoint t1 = t0 + std::chrono::seconds(1);
    auto out2 = tx.begin(LEVEL2, "keyBBB", t1);
    EXPECT_TRUE(out2.has_value());
}

// ---------------------------------------------------------------------------
// 9. armed_output without begin returns nullopt
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, armed_output_without_begin_returns_nullopt)
{
    JamKeyTransaction tx;
    auto out = tx.armed_output();
    EXPECT_FALSE(out.has_value());
}

// ---------------------------------------------------------------------------
// 10. armed_output after begin returns output
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, armed_output_after_begin_returns_output)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    auto begin_out = tx.begin(LEVEL1, "fcYqTC", t0);
    ASSERT_TRUE(begin_out.has_value());

    auto armed = tx.armed_output();
    ASSERT_TRUE(armed.has_value());
    EXPECT_EQ(armed->radar_cmd, begin_out->radar_cmd);
    EXPECT_EQ(armed->password_type, 2);
}

// ---------------------------------------------------------------------------
// 11. armed_output after write returns nullopt
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, armed_output_after_write_returns_nullopt)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    tx.begin(LEVEL1, "fcYqTC", t0);
    tx.on_serial_write();

    auto out = tx.armed_output();
    EXPECT_FALSE(out.has_value());
}

// ---------------------------------------------------------------------------
// 12. pending after begin returns true
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, pending_after_begin_returns_true)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    tx.begin(LEVEL1, "fcYqTC", t0);
    EXPECT_TRUE(tx.pending());
}

// ---------------------------------------------------------------------------
// 13. reset clears pending state
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, reset_clears_pending_state)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    tx.begin(LEVEL1, "fcYqTC", t0);
    ASSERT_TRUE(tx.pending());

    tx.reset();
    EXPECT_FALSE(tx.pending());
    EXPECT_FALSE(tx.accepted());
    EXPECT_FALSE(tx.armed_output().has_value());
}

// ---------------------------------------------------------------------------
// 14. on_serial_write without begin returns false
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, on_serial_write_without_begin_returns_false)
{
    JamKeyTransaction tx;
    bool result = tx.on_serial_write();
    EXPECT_FALSE(result);
}

// ---------------------------------------------------------------------------
// 15. on_radar_info before send returns false
// ---------------------------------------------------------------------------
TEST(JamKeyTransactionTest, on_radar_info_before_send_returns_false)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    tx.begin(LEVEL1, "fcYqTC", t0);
    // NOT calling on_serial_write() — so sent_ is still false
    TimePoint t1 = t0 + std::chrono::seconds(2);
    bool result = tx.on_radar_info(LEVEL2, t1);
    EXPECT_FALSE(result);
    EXPECT_FALSE(tx.accepted());
}

TEST(JamKeyTransactionTest, radar_cmd_monotonic_across_multiple_begin)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    auto out1 = tx.begin(LEVEL1, "fcYqTC", t0);
    ASSERT_TRUE(out1.has_value());
    uint8_t first = out1->radar_cmd;

    auto out2 = tx.begin(LEVEL2, "abcd12", t0 + std::chrono::seconds(11));
    ASSERT_TRUE(out2.has_value());
    uint8_t second = out2->radar_cmd;

    EXPECT_EQ(second, static_cast<uint8_t>(first + 1));
}

TEST(JamKeyTransactionTest, radar_cmd_not_reset_by_reset)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    auto out1 = tx.begin(LEVEL1, "fcYqTC", t0);
    ASSERT_TRUE(out1.has_value());
    uint8_t before = out1->radar_cmd;

    tx.reset();

    auto out2 = tx.begin(LEVEL2, "abcd12", t0 + std::chrono::seconds(11));
    ASSERT_TRUE(out2.has_value());
    uint8_t after = out2->radar_cmd;

    EXPECT_EQ(after, static_cast<uint8_t>(before + 1));
}

TEST(JamKeyTransactionTest, radar_cmd_overflow)
{
    JamKeyTransaction tx;
    TimePoint t0 = Clock::now();

    for (int i = 0; i < 255; ++i) {
        tx.begin(LEVEL1, "fcYqTC", t0 + std::chrono::seconds(i * 11));
    }

    auto out = tx.begin(LEVEL1, "abcd12", t0 + std::chrono::seconds(255 * 11));
    ASSERT_TRUE(out.has_value());
    EXPECT_EQ(out->radar_cmd, 0);
}

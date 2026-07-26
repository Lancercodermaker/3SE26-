#include "robot_referee/JamKeyTransaction.hpp"

#include <algorithm>
#include <cctype>
#include <string>

std::optional<JamKeyOutput> JamKeyTransaction::begin(
    uint8_t level,
    const std::string& key,
    std::chrono::steady_clock::time_point now)
{
    // ── Key validation ──────────────────────────────────────────────
    if (key.size() != 6) {
        return std::nullopt;
    }

    if (!std::all_of(key.begin(), key.end(), [](unsigned char ch) {
            return std::isalnum(ch) != 0;
        })) {
        return std::nullopt;
    }

    // ── Cooldown check — same (level, key) must not repeat within 10 s ─
    if (level == last_level_ && key == last_key_ &&
        (now - last_time_) < COOLDOWN) {
        return std::nullopt;
    }

    // ── Arm the transaction ─────────────────────────────────────────
    ++radar_cmd_;

    has_pending_   = true;
    pending_level_ = level;
    pending_key_   = key;
    pending_time_  = now;
    pending_since_ = now;
    sent_          = false;
    accepted_      = false;

    // Update cooldown tracking
    last_level_ = level;
    last_key_   = key;
    last_time_  = now;

    // Build output
    JamKeyOutput out;
    out.radar_cmd = radar_cmd_;
    for (std::size_t i = 0; i < 6; ++i) {
        out.key_bytes[i] = static_cast<uint8_t>(key[i]);
    }
    pending_output_ = out;
    return out;
}

std::optional<JamKeyOutput> JamKeyTransaction::armed_output() const
{
    if (!has_pending_ || sent_) {
        return std::nullopt;
    }
    return pending_output_;
}

bool JamKeyTransaction::on_serial_write()
{
    if (!has_pending_) {
        return false;
    }
    sent_ = true;
    return accepted_;
}

bool JamKeyTransaction::on_radar_info(
    uint8_t new_level,
    std::chrono::steady_clock::time_point /*now*/)
{
    if (!has_pending_ || !sent_) {
        return false;
    }
    if (new_level > pending_level_) {
        accepted_ = true;
        return true;
    }
    return false;
}

bool JamKeyTransaction::pending() const
{
    return has_pending_;
}

bool JamKeyTransaction::accepted() const
{
    return accepted_;
}

uint8_t JamKeyTransaction::next_radar_cmd()
{
    return ++radar_cmd_;
}

uint8_t JamKeyTransaction::radar_cmd() const
{
    return radar_cmd_;
}

void JamKeyTransaction::reset()
{
    has_pending_ = false;
    pending_level_ = 0;
    pending_key_.clear();
    pending_time_ = {};
    pending_since_ = {};
    sent_     = false;
    accepted_ = false;
    // NOTE: radar_cmd_ and cooldown fields are intentionally NOT reset —
    //       radar_cmd_ is a session-wide monotonic counter and the cooldown
    //       should survive a transaction reset.
}

bool JamKeyTransaction::has_expired(std::chrono::steady_clock::time_point deadline) const
{
    return has_pending_ && pending_since_ > deadline;
}

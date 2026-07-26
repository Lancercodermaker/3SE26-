#pragma once
#include <chrono>
#include <cstdint>
#include <optional>
#include <string>

/// Output of a successful begin() call — all the data needed to build
/// the 0x0301/0x0121 robot_interaction_data_t frame for type-2 key verification.
struct JamKeyOutput {
    uint16_t cmd_id = 0x0301;
    uint16_t data_cmd_id = 0x0121;
    uint16_t sender_id = 0;       // set externally by the caller
    uint16_t receiver_id = 0x8080;
    uint8_t  radar_cmd = 0;       // monotonic counter
    uint8_t  password_type = 2;
    uint8_t  key_bytes[6] = {};
};

/// Pure state machine for V1.3.1 type-2 key verification.
///
/// Lifecycle:
///   1. begin(level, key, timestamp) — validate key, check cooldown, arm transaction.
///   2. on_serial_write()           — mark the frame as sent.
///   3. on_radar_info(new_level)    — close acceptance when level increases.
///
/// Constraints:
///   - Key must be exactly 6 alphanumeric ASCII bytes.
///   - Same (level, key) pair cannot repeat within 10 seconds.
///   - Success is NOT serial write — it is only confirmed by a subsequent
///     0x020E level increase (i.e. new_level > pending_level).
class JamKeyTransaction {
public:
    JamKeyTransaction() = default;

    /// Validate key and arm a new transaction.  Returns the output data
    /// needed to build the wire frame, or nullopt if the key is invalid
    /// or the cooldown window has not elapsed.
    std::optional<JamKeyOutput> begin(uint8_t level,
                                      const std::string& key,
                                      std::chrono::steady_clock::time_point now);

    /// Called after the frame has been serialised.  Returns true if the
    /// transaction has already been accepted (unlikely at this point in
    /// normal operation).
    bool on_serial_write();

    /// Called when a 0x020E RADAR_INFO frame arrives.  Returns true if
    /// new_level > pending_level, which closes acceptance.
    bool on_radar_info(uint8_t new_level,
                       std::chrono::steady_clock::time_point now);

    /// Returns the output data if a transaction is armed (pending, not yet sent).
    /// The caller consumes this once and calls on_serial_write() immediately after.
    std::optional<JamKeyOutput> armed_output() const;

    /// True while a transaction is armed (after begin(), before reset/acceptance).
    bool pending() const;

    /// True after acceptance has been confirmed via on_radar_info().
    bool accepted() const;

    uint8_t next_radar_cmd();
    uint8_t radar_cmd() const;
    void reset();

    /// Returns true if the transaction has been pending longer than the deadline.
    bool has_expired(std::chrono::steady_clock::time_point deadline) const;

private:
    static constexpr std::chrono::seconds COOLDOWN{10};

    uint8_t  radar_cmd_{0};

    bool      has_pending_{false};
    uint8_t   pending_level_{0};
    std::string pending_key_;
    std::chrono::steady_clock::time_point pending_time_{};
    std::chrono::steady_clock::time_point pending_since_{};
    JamKeyOutput pending_output_{};

    bool      sent_{false};
    bool      accepted_{false};

    // Cooldown — last (level, key, timestamp) that was attempted via begin().
    uint8_t   last_level_{0};
    std::string last_key_;
    std::chrono::steady_clock::time_point last_time_{};
};

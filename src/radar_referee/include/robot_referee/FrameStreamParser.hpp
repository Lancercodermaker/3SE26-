#pragma once
#include <cstdint>
#include <cstddef>
#include <vector>

#include "robot_referee/RefereeProtocol.hpp"

// Protocol maximum data_length; frames declaring larger data_length are rejected.
// 128 bytes covers the largest known RoboMaster user_data payload (112 bytes) plus margin.
inline constexpr std::uint16_t kFrameStreamParserMaxDataLength =
    PROTOCOL_MAX_DATA_LENGTH;
static_assert(kFrameStreamParserMaxDataLength == 128,
              "The stream parser payload boundary must remain 128 bytes.");

class FrameStreamParser {
public:
    FrameStreamParser() = default;

    // Push raw bytes into the parser. Returns all complete, validated frames extracted.
    std::vector<std::vector<uint8_t>> push(const std::vector<uint8_t>& data);

    // Reset internal state. Discards leftover partial bytes.
    void reset();

    // Number of bytes currently buffered (partial frame data).
    std::size_t buffered_bytes() const;

private:
    std::vector<uint8_t> buffer_;
};

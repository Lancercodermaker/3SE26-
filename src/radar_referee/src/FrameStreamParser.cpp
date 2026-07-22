#include "robot_referee/FrameStreamParser.hpp"
#include "robot_referee/CRC.hpp"
#include "robot_referee/RefereeProtocol.hpp"

#include <cstdint>
#include <cstddef>
#include <vector>

// =============================================================================
// FrameStreamParser — bounded incremental frame parser.
//
// Consumes raw bytes and extracts complete, validated RoboMaster Referee
// System frames.  Frames are delimited by SOF (0xA5) and protected by
// CRC8 (header) and CRC16 (full frame).
// =============================================================================

std::vector<std::vector<uint8_t>> FrameStreamParser::push(const std::vector<uint8_t>& data)
{
    // Append incoming data to the internal buffer.
    buffer_.insert(buffer_.end(), data.begin(), data.end());

    std::vector<std::vector<uint8_t>> results;
    std::size_t pos = 0;

    // The while-condition guarantees at least FRAME_HEADER_SIZE (5) bytes
    // remain from the current position — enough to check SOF and CRC8.
    while (pos + FRAME_HEADER_SIZE <= buffer_.size())
    {
        // ------------------------------------------------------------------
        // Step 1 — Expect SOF byte 0xA5
        // ------------------------------------------------------------------
        if (buffer_[pos + SOF_OFFSET] != 0xA5)
        {
            pos += 1;
            continue;
        }

        // ------------------------------------------------------------------
        // Step 2 — Full-header availability (redundant check for clarity)
        // ------------------------------------------------------------------
        if (pos + FRAME_HEADER_SIZE > buffer_.size())
        {
            break;
        }

        // ------------------------------------------------------------------
        // Step 3 — Verify CRC8 on the 5-byte header
        // ------------------------------------------------------------------
        unsigned char* hdr = reinterpret_cast<unsigned char*>(&buffer_[pos]);
        if (!Verify_CRC8_Check_Sum(hdr, static_cast<unsigned int>(FRAME_HEADER_SIZE)))
        {
            pos += 1;      // discard this 0xA5, resume scan from next byte
            continue;
        }

        // ------------------------------------------------------------------
        // Step 4 — Parse data_length (little-endian at offset 1-2)
        // ------------------------------------------------------------------
        uint16_t data_length = static_cast<uint16_t>(
            static_cast<uint16_t>(buffer_[pos + DATA_LENGTH_OFFSET]) |
            (static_cast<uint16_t>(buffer_[pos + DATA_LENGTH_OFFSET + 1]) << 8));

        // ------------------------------------------------------------------
        // Step 5 — Reject declared length exceeding protocol maximum
        // ------------------------------------------------------------------
        if (data_length > kFrameStreamParserMaxDataLength)
        {
            pos += 1;
            continue;
        }

        // ------------------------------------------------------------------
        // Step 6 — Wait for the full frame to arrive
        // ------------------------------------------------------------------
        std::size_t frame_size = FRAME_SIZE(data_length);
        if (pos + frame_size > buffer_.size())
        {
            break;          // not enough data yet — preserve buffer for next push
        }

        // ------------------------------------------------------------------
        // Step 7 — Verify CRC16 on the complete frame
        // ------------------------------------------------------------------
        if (!Verify_CRC16_Check_Sum(
                &buffer_[pos],
                static_cast<uint32_t>(frame_size)))
        {
            pos += 1;       // advance by one byte; resume sync scan from next byte
            continue;
        }

        // ------------------------------------------------------------------
        // Step 8 — Extract the validated frame
        // ------------------------------------------------------------------
        results.emplace_back(
            buffer_.begin() + static_cast<std::ptrdiff_t>(pos),
            buffer_.begin() + static_cast<std::ptrdiff_t>(pos + frame_size));

        pos += frame_size;  // advance past the complete frame
    }

    // Discard consumed bytes — only the unprocessed tail remains in buffer_.
    if (pos > 0)
    {
        buffer_.erase(
            buffer_.begin(),
            buffer_.begin() + static_cast<std::ptrdiff_t>(pos));
    }

    return results;
}

void FrameStreamParser::reset()
{
    buffer_.clear();
}

std::size_t FrameStreamParser::buffered_bytes() const
{
    return buffer_.size();
}

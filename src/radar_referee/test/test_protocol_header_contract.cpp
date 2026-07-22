#include "robot_referee/RefereeProtocol.hpp"

#include <gtest/gtest.h>

// Keep the protocol header ahead of the parser so this test verifies both its
// standalone dependencies and the production macro boundary.
#include "robot_referee/FrameStreamParser.hpp"

static_assert(PROTOCOL_MAX_DATA_LENGTH == 128,
              "The referee protocol maximum payload must remain 128 bytes.");
static_assert(kFrameStreamParserMaxDataLength == PROTOCOL_MAX_DATA_LENGTH,
              "The stream parser boundary must track the protocol maximum.");

TEST(ProtocolHeaderContractTest, parser_boundary_matches_protocol_maximum)
{
    EXPECT_EQ(kFrameStreamParserMaxDataLength, 128U);
}

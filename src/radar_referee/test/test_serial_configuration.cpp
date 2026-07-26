#include <gtest/gtest.h>
#include <chrono>
#include <mutex>
#include <string>
#include <thread>

#include <boost/asio.hpp>
#include "robot_referee/SendReceive.hpp"

// =============================================================================
// resolveSerialPort — pure function tests (no ROS, no hardware)
// =============================================================================

TEST(SerialConfiguration, default_serial_port_is_ttyUSB0)
{
    // When given the default path, it should be accepted
    std::string result = resolveSerialPort("/dev/ttyUSB0");
    EXPECT_EQ(result, "/dev/ttyUSB0");
}

TEST(SerialConfiguration, ros_param_overrides_default)
{
    // When ROS param provides a different valid path
    std::string result = resolveSerialPort("/dev/ttyACM0");
    EXPECT_EQ(result, "/dev/ttyACM0");
}

TEST(SerialConfiguration, reject_empty_serial_port)
{
    // Empty string should throw
    EXPECT_THROW({
        resolveSerialPort("");
    }, std::invalid_argument);
}

TEST(SerialConfiguration, reject_non_device_path)
{
    // Path not starting with /dev/ should throw
    EXPECT_THROW({
        resolveSerialPort("COM3");
    }, std::invalid_argument);
}

TEST(SerialConfiguration, reject_relative_path)
{
    // Relative path should throw
    EXPECT_THROW({
        resolveSerialPort("ttyUSB0");
    }, std::invalid_argument);
}

TEST(SerialConfiguration, reject_arbitrary_path)
{
    // Arbitrary absolute path should throw
    EXPECT_THROW({
        resolveSerialPort("/home/user/serial");
    }, std::invalid_argument);
}

TEST(SerialConfiguration, accept_pty_path)
{
    // /dev/pts/* paths are accepted for testing
    std::string result = resolveSerialPort("/dev/pts/5");
    EXPECT_EQ(result, "/dev/pts/5");
}

TEST(SerialConfiguration, accept_pty_path_0)
{
    std::string result = resolveSerialPort("/dev/pts/0");
    EXPECT_EQ(result, "/dev/pts/0");
}

TEST(SerialConfiguration, accept_pty_path_high_number)
{
    std::string result = resolveSerialPort("/dev/pts/99");
    EXPECT_EQ(result, "/dev/pts/99");
}

TEST(SerialConfiguration, accept_serial_by_id)
{
    // /dev/serial/by-id/... is under /dev/
    std::string result = resolveSerialPort("/dev/serial/by-id/usb-1234");
    EXPECT_EQ(result, "/dev/serial/by-id/usb-1234");
}

TEST(SerialConfiguration, accept_serial_by_path)
{
    std::string result = resolveSerialPort("/dev/serial/by-path/pci-0000:00:14.0-usb-0:1:1.0");
    EXPECT_EQ(result, "/dev/serial/by-path/pci-0000:00:14.0-usb-0:1:1.0");
}

TEST(SerialConfiguration, accept_ttyS_devices)
{
    // Legacy serial ports
    std::string result = resolveSerialPort("/dev/ttyS0");
    EXPECT_EQ(result, "/dev/ttyS0");
}

TEST(SerialConfiguration, accept_ttyACM_devices)
{
    std::string result = resolveSerialPort("/dev/ttyACM0");
    EXPECT_EQ(result, "/dev/ttyACM0");
}

TEST(SerialConfiguration, reject_whitespace_only)
{
    // Whitespace-only string — still doesn't start with /dev/
    EXPECT_THROW({
        resolveSerialPort("   ");
    }, std::invalid_argument);
}

// =============================================================================
// setupSerialPortWithRetry — bounded retry test
// =============================================================================

TEST(SerialConfiguration, bounded_open_timeout_returns_false)
{
    // Use a port that cannot exist so every attempt fails
    boost::asio::io_context io;
    SerialPort sp(io);

    auto start = std::chrono::steady_clock::now();
    bool result = setupSerialPortWithRetry(sp, "/dev/does-not-exist",
                                            std::chrono::milliseconds(500));
    auto elapsed = std::chrono::steady_clock::now() - start;

    EXPECT_FALSE(result);
    // Should complete well under the 5-second default limit
    EXPECT_LT(elapsed, std::chrono::milliseconds(2000));
    // Should have waited at least close to the 500 ms timeout
    EXPECT_GT(elapsed, std::chrono::milliseconds(400));
}

TEST(SerialConfiguration, bounded_open_timeout_short)
{
    boost::asio::io_context io;
    SerialPort sp(io);

    auto start = std::chrono::steady_clock::now();
    bool result = setupSerialPortWithRetry(sp, "/dev/does-not-exist",
                                            std::chrono::milliseconds(100));
    auto elapsed = std::chrono::steady_clock::now() - start;

    EXPECT_FALSE(result);
    // Short timeout should finish quickly
    EXPECT_LT(elapsed, std::chrono::milliseconds(500));
    EXPECT_GT(elapsed, std::chrono::milliseconds(80));
}

TEST(SerialConfiguration, bounded_open_timeout_not_infinite)
{
    // This is the critical test: the retry MUST be bounded (not infinite)
    boost::asio::io_context io;
    SerialPort sp(io);

    auto start = std::chrono::steady_clock::now();
    // Use a very short timeout to ensure it's bounded
    bool result = setupSerialPortWithRetry(sp, "/dev/missing-device",
                                            std::chrono::milliseconds(50));
    auto elapsed = std::chrono::steady_clock::now() - start;

    EXPECT_FALSE(result);
    // Must return within 2 seconds — an infinite loop would never return
    EXPECT_LT(elapsed, std::chrono::seconds(2));
}

// =============================================================================
// syncToFrameStart — closed/invalid port returns empty vector
// =============================================================================

TEST(SerialConfigurationTest, syncToFrameStartWithClosedPort)
{
    // syncToFrameStart requires an open serial port.
    // With a closed/invalid port, read_some fails immediately,
    // bytesRead remains 0, and the function returns an empty vector.
    boost::asio::io_context io;
    boost::asio::serial_port sp(io);
    std::mutex sp_mutex;

    FrameStreamParser parser;
    auto result = syncToFrameStart(sp, sp_mutex, parser, 128, 10);
    EXPECT_TRUE(result.empty());
}

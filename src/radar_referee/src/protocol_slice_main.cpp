#include <iostream>
#include <thread>
#include <chrono>

#include "rclcpp/rclcpp.hpp"
#include "robot_referee/RefereeControl.hpp"

/**
 * @brief radar_protocol_slice — minimal ROS node running only the protocol
 *        functions: serial receive, ROS spin, RadarContext publish, JamCode
 *        subscribe, and key transmission.
 *
 *        This slice does NOT start location processing, vulnerability, robot
 *        info, event info, outpost alive, or map polygon init.
 */
int main(int argc, char **argv)
{
    rclcpp::init(argc, argv);

    // protocol_only=true: skip location/detect-result/match-info subscriptions
    auto controller = std::make_shared<RefereeControl>(true);
    controller->refereeInit();

    // If refereeInit failed (e.g. serial timeout), rclcpp has been shut down
    if (!rclcpp::ok())
    {
        return 1;
    }

    // --- Command thread: receive + process serial frames ---
    std::thread commandThread([&controller]() {
        while (rclcpp::ok())
        {
            if (controller->getCommand())
            {
                controller->executeCommand();
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
        }
    });

    // --- Key thread: transmit type-2 key verification via serial ---
    std::thread keyThread([&controller]() {
        while (rclcpp::ok())
        {
            controller->sendKey();
            std::this_thread::sleep_for(std::chrono::milliseconds(1000));
        }
    });

    // --- Spin loop ---
    while (rclcpp::ok())
    {
        rclcpp::spin_some(controller);
        rclcpp::sleep_for(std::chrono::milliseconds(10));
    }

    commandThread.join();
    keyThread.join();

    rclcpp::shutdown();
    return 0;
}

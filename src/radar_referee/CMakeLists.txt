cmake_minimum_required(VERSION 3.8)
project(radar_referee)

if(NOT CMAKE_CXX_STANDARD)
  set(CMAKE_CXX_STANDARD 17)
endif()
set(CMAKE_CXX_STANDARD_REQUIRED ON)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(std_msgs REQUIRED)
find_package(OpenCV REQUIRED)
find_package(Boost REQUIRED COMPONENTS system)
find_package(vision_interface REQUIRED)
find_package(sdr_receiver REQUIRED)
if(BUILD_TESTING)
  find_package(ament_cmake_gtest REQUIRED)
endif()

# --- Shared protocol object library ---
# Both radar_node and radar_protocol_slice link the SAME production sources.
add_library(radar_protocol OBJECT
  src/RefereeControl.cpp
  src/SendReceive.cpp
  src/CRC.cpp
  src/FrameStreamParser.cpp
  src/JamKeyTransaction.cpp
  src/log_sys.cpp
)

target_include_directories(radar_protocol PUBLIC
  ${CMAKE_CURRENT_SOURCE_DIR}/include
  ${OpenCV_INCLUDE_DIRS}
)

ament_target_dependencies(radar_protocol
  rclcpp
  std_msgs
  vision_interface
  sdr_receiver
)

target_link_libraries(radar_protocol
  ${OpenCV_LIBS}
  Boost::system
)

# --- Full radar node ---
add_executable(radar_node
  src/node_main.cpp
  $<TARGET_OBJECTS:radar_protocol>
)

target_include_directories(radar_node PUBLIC
  ${CMAKE_CURRENT_SOURCE_DIR}/include
  ${OpenCV_INCLUDE_DIRS}
)

ament_target_dependencies(radar_node
  rclcpp
  std_msgs
  vision_interface
  sdr_receiver
)

target_link_libraries(radar_node
  ${OpenCV_LIBS}
  Boost::system
)

# --- Protocol slice (minimal: serial + jam-code + key + spin) ---
add_executable(radar_protocol_slice
  src/protocol_slice_main.cpp
  $<TARGET_OBJECTS:radar_protocol>
)

target_include_directories(radar_protocol_slice PUBLIC
  ${CMAKE_CURRENT_SOURCE_DIR}/include
  ${OpenCV_INCLUDE_DIRS}
)

ament_target_dependencies(radar_protocol_slice
  rclcpp
  std_msgs
  vision_interface
  sdr_receiver
)

target_link_libraries(radar_protocol_slice
  ${OpenCV_LIBS}
  Boost::system
)

# --- Install ---
install(TARGETS radar_node radar_protocol_slice
  DESTINATION lib/${PROJECT_NAME}
)

install(DIRECTORY launch
  DESTINATION share/${PROJECT_NAME}
)

if(BUILD_TESTING)
  # --- Tests ---
  ament_add_gtest(test_protocol_header_contract
    test/test_protocol_header_contract.cpp
  )

  target_include_directories(test_protocol_header_contract PUBLIC
    ${CMAKE_CURRENT_SOURCE_DIR}/include
  )

  ament_add_gtest(test_frame_stream_parser
    test/test_frame_stream_parser.cpp
    $<TARGET_OBJECTS:radar_protocol>
  )

  target_include_directories(test_frame_stream_parser PUBLIC
    ${CMAKE_CURRENT_SOURCE_DIR}/include
  )

  # TARGET_OBJECTS adds radar_protocol's object files but does not propagate
  # the object library's link interface to this test executable.
  ament_target_dependencies(test_frame_stream_parser
    rclcpp
    std_msgs
    vision_interface
    sdr_receiver
  )

  target_link_libraries(test_frame_stream_parser
    ${OpenCV_LIBS}
    Boost::system
  )

  ament_add_gtest(test_jam_key_transaction
    test/test_jam_key_transaction.cpp
    src/JamKeyTransaction.cpp
  )

  target_include_directories(test_jam_key_transaction PUBLIC
    ${CMAKE_CURRENT_SOURCE_DIR}/include
  )

  ament_add_gtest(test_serial_configuration
    test/test_serial_configuration.cpp
    $<TARGET_OBJECTS:radar_protocol>
  )

  target_include_directories(test_serial_configuration PUBLIC
    ${CMAKE_CURRENT_SOURCE_DIR}/include
  )

  ament_target_dependencies(test_serial_configuration
    rclcpp
    std_msgs
    vision_interface
    sdr_receiver
  )

  target_link_libraries(test_serial_configuration
    ${OpenCV_LIBS}
    Boost::system
  )

  ament_add_gtest(test_referee_control
    test/test_referee_control.cpp
    $<TARGET_OBJECTS:radar_protocol>
  )

  target_include_directories(test_referee_control PUBLIC
    ${CMAKE_CURRENT_SOURCE_DIR}/include
    ${OpenCV_INCLUDE_DIRS}
  )

  ament_target_dependencies(test_referee_control
    rclcpp
    std_msgs
    vision_interface
    sdr_receiver
  )

  target_link_libraries(test_referee_control
    ${OpenCV_LIBS}
    Boost::system
  )

  ament_add_gtest(test_cmd_process
    test/test_cmd_process.cpp
    src/SendReceive.cpp
    src/CRC.cpp
    src/FrameStreamParser.cpp
  )

  target_include_directories(test_cmd_process PUBLIC
    ${CMAKE_CURRENT_SOURCE_DIR}/include
  )

  ament_target_dependencies(test_cmd_process
    rclcpp
    std_msgs
    vision_interface
    sdr_receiver
  )

  target_link_libraries(test_cmd_process
    ${OpenCV_LIBS}
    Boost::system
  )

  ament_add_gtest(test_frame_preprocess
    test/test_frame_preprocess.cpp
    src/SendReceive.cpp
    src/CRC.cpp
    src/FrameStreamParser.cpp
  )

  target_include_directories(test_frame_preprocess PUBLIC
    ${CMAKE_CURRENT_SOURCE_DIR}/include
  )

  ament_target_dependencies(test_frame_preprocess
    rclcpp
    std_msgs
    vision_interface
    sdr_receiver
  )

  target_link_libraries(test_frame_preprocess
    ${OpenCV_LIBS}
    Boost::system
  )
endif()

ament_package()

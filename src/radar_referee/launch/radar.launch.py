from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    serial_port_arg = DeclareLaunchArgument(
        'serial_port',
        default_value='/dev/ttyUSB0',
        description='Serial port device path for referee communication'
    )

    serial_open_timeout_arg = DeclareLaunchArgument(
        'serial_open_timeout_ms',
        default_value='5000',
        description='Maximum time (ms) to retry opening the serial port'
    )

    radar_node = Node(
        package='radar_referee',
        executable='radar_node',
        name='radar_node',
        output='screen',
        parameters=[{
            'serial_port': LaunchConfiguration('serial_port'),
            'serial_open_timeout_ms': LaunchConfiguration('serial_open_timeout_ms'),
        }]
    )

    return LaunchDescription([
        serial_port_arg,
        serial_open_timeout_arg,
        radar_node,
    ])

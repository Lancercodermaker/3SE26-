#!/usr/bin/env python3
"""Mock JamCode publisher for closed-loop testing.

Subscribes to /judge/radar_context and publishes /sdr/jam_code when the
context indicates an in-match key-mutable state.  This allows the radar
protocol slice to arm a JamKeyTransaction and emit a type-2 0x0301
response on the PTY serial line.
"""
from __future__ import annotations

import rclpy
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy

from sdr_receiver.msg import JamCode, RadarContext


class MockJamCodePublisher(Node):
    """Publish JamCode when RadarContext indicates key-mutable match state."""

    def __init__(self) -> None:
        super().__init__("mock_jam_code_publisher")
        self.declare_parameter("key_prefix", "MOCK")
        self.declare_parameter("publish_once_per_level", True)

        prefix: str = str(self.get_parameter("key_prefix").value)
        self._once_per_level = bool(
            self.get_parameter("publish_once_per_level").value
        )

        # Build deterministic 6-byte alphanumeric keys per level
        self._level_keys: dict[int, str] = {
            1: f"{prefix}01",
            2: f"{prefix}02",
            3: f"{prefix}03",
        }

        qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=5,
            reliability=ReliabilityPolicy.RELIABLE,
        )

        self._pub = self.create_publisher(JamCode, "/sdr/jam_code", qos)
        self._sub = self.create_subscription(
            RadarContext,
            "/judge/radar_context",
            self._on_context,
            qos,
        )

        self._published_levels: set[int] = set()
        self.get_logger().info("MockJamCodePublisher ready")

    def _on_context(self, msg: RadarContext) -> None:
        level = int(msg.jam_level)
        if not (
            msg.referee_online
            and msg.game_progress == 4
            and msg.key_mutable
            and level > 0
        ):
            return

        if self._once_per_level and level in self._published_levels:
            return

        key_str = self._level_keys.get(level, "MOCK00")
        if len(key_str) != 6:
            key_str = (key_str + "000000")[:6]

        jam = JamCode()
        jam.header.stamp = self.get_clock().now().to_msg()
        jam.valid = True
        jam.command_id = 0x0301
        jam.level = level
        jam.team = "RED" if msg.self_color == 0 else "BLUE"
        jam.target = "mock_target"
        jam.radio_mode = "mock_mode"
        jam.rf_state = "mock_state"
        jam.radar_info_raw = msg.radar_info_raw
        jam.key_mutable = msg.key_mutable
        jam.key = [ord(c) for c in key_str]
        jam.ascii_code = key_str

        self._pub.publish(jam)
        self._published_levels.add(level)
        self.get_logger().info(
            f"Published JamCode level={level} key={key_str}"
        )


def main(args: list[str] | None = None) -> None:
    rclpy.init(args=args)
    node = MockJamCodePublisher()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        try:
            rclpy.shutdown()
        except Exception:
            pass


if __name__ == "__main__":
    main()

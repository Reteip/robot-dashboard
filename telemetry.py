#!/usr/bin/env python3
"""Collect live ROS 2 robot telemetry into a lightweight JSON cache."""

from __future__ import annotations

import json
import math
import os
import tempfile
import time
from pathlib import Path

import rclpy
from geometry_msgs.msg import TransformStamped, Twist
from nav_msgs.msg import Odometry
from rclpy.duration import Duration
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import Float32, String
from tf2_ros import Buffer, TransformException, TransformListener


CACHE = Path(os.environ.get("M3_TELEMETRY_CACHE", "/tmp/m3-dashboard-telemetry.json"))


def quaternion_to_euler(x: float, y: float, z: float, w: float) -> list[float]:
    sinr_cosp = 2 * (w * x + y * z)
    cosr_cosp = 1 - 2 * (x * x + y * y)
    roll = math.atan2(sinr_cosp, cosr_cosp)
    sinp = 2 * (w * y - z * x)
    pitch = math.copysign(math.pi / 2, sinp) if abs(sinp) >= 1 else math.asin(sinp)
    siny_cosp = 2 * (w * z + x * y)
    cosy_cosp = 1 - 2 * (y * y + z * z)
    yaw = math.atan2(siny_cosp, cosy_cosp)
    return [round(math.degrees(value), 1) for value in (roll, pitch, yaw)]


def battery_percent(voltage: float) -> int:
    """Estimate a 3S lithium pack state from its resting voltage curve."""
    curve = [
        (9.9, 0), (10.8, 5), (11.1, 10), (11.4, 30),
        (11.7, 55), (12.0, 75), (12.3, 90), (12.6, 100),
    ]
    if voltage <= curve[0][0]:
        return 0
    if voltage >= curve[-1][0]:
        return 100
    for (low_v, low_p), (high_v, high_p) in zip(curve, curve[1:]):
        if low_v <= voltage <= high_v:
            ratio = (voltage - low_v) / (high_v - low_v)
            return round(low_p + ratio * (high_p - low_p))
    return 0


class TelemetryNode(Node):
    def __init__(self) -> None:
        super().__init__("m3_dashboard_telemetry")
        self.data: dict[str, object] = {
            "collector_version": 5,
            "updated": 0,
            "joints": {"available": False, "values": []},
            "end_effector": {"available": False, "frame": "arm5"},
            "motion": {"available": False, "linear_mps": 0.0, "angular_dps": 0.0},
            "command": {
                "available": False, "sequence": 0, "received": 0,
                "active": False, "linear_x": 0.0, "linear_y": 0.0, "angular_z": 0.0,
            },
            "battery": {"available": False, "voltage": None, "percent": None, "estimated": True},
            "speech": {"available": True, "text": "", "speaking": False, "started": 0},
            "mood": {"available": False, "name": "default", "sequence": 0, "received": 0},
        }
        self.tf_buffer = Buffer(cache_time=Duration(seconds=5))
        self.tf_listener = TransformListener(self.tf_buffer, self)
        self.create_subscription(JointState, "/arm_status/arm_joint", self.on_joints, 10)
        self.create_subscription(Odometry, "/odom_raw", self.on_odometry, 10)
        self.create_subscription(Twist, "/cmd_vel", self.on_command, 10)
        self.create_subscription(Float32, "/battery", self.on_battery, 10)
        self.create_subscription(String, "/tts", self.on_speech, 10)
        self.create_subscription(String, "/robot_mood", self.on_mood, 10)
        self.create_timer(0.25, self.update_transform)
        # A short cache interval lets the display react promptly without coupling
        # its animation frame rate to ROS callback timing.
        self.create_timer(0.1, self.write_cache)

    def touch(self) -> None:
        self.data["updated"] = time.time()

    def on_joints(self, message: JointState) -> None:
        values = []
        for index, position in enumerate(message.position[:6]):
            name = message.name[index] if index < len(message.name) else f"joint_{index + 1}"
            values.append({"name": name, "degrees": round(math.degrees(position), 1)})
        self.data["joints"] = {"available": bool(values), "values": values}
        self.touch()

    def on_odometry(self, message: Odometry) -> None:
        twist = message.twist.twist
        self.data["motion"] = {
            "available": True,
            "linear_mps": round(math.hypot(twist.linear.x, twist.linear.y), 3),
            "linear_x": round(twist.linear.x, 3),
            "linear_y": round(twist.linear.y, 3),
            "angular_dps": round(math.degrees(twist.angular.z), 1),
        }
        self.touch()

    def on_command(self, message: Twist) -> None:
        now = time.time()
        previous = self.data.get("command", {})
        sequence = int(previous.get("sequence", 0)) + 1 if isinstance(previous, dict) else 1
        linear_x = float(message.linear.x)
        linear_y = float(message.linear.y)
        angular_z = float(message.angular.z)
        self.data["command"] = {
            "available": True,
            "sequence": sequence,
            "received": now,
            "active": any(abs(value) > 0.001 for value in (linear_x, linear_y, angular_z)),
            "linear_x": round(linear_x, 3),
            "linear_y": round(linear_y, 3),
            "angular_z": round(angular_z, 3),
        }
        self.touch()

    def on_speech(self, message: String) -> None:
        text = message.data.strip()
        now = time.time()
        # The TTS topic carries text rather than audio timing. This estimate
        # keeps the expression active for a natural reading duration.
        duration = min(max(len(text) * 0.095 + 1.5, 2.0), 60.0)
        self.data["speech"] = {
            "available": True,
            "text": text,
            "speaking": bool(text),
            "started": now,
            "speaking_until": now + duration,
        }
        self.touch()

    def on_mood(self, message: String) -> None:
        name = message.data.strip().lower().replace("_", "-")
        allowed = {"default", "happy", "tired", "angry", "laugh", "confused", "blink"}
        if name not in allowed:
            self.get_logger().warning(f"Ignoring unknown robot mood: {name}")
            return
        previous = self.data.get("mood", {})
        sequence = int(previous.get("sequence", 0)) + 1 if isinstance(previous, dict) else 1
        self.data["mood"] = {
            "available": True,
            "name": name,
            "sequence": sequence,
            "received": time.time(),
        }
        self.touch()

    def on_battery(self, message: Float32) -> None:
        voltage = round(float(message.data), 2)
        self.data["battery"] = {
            "available": True,
            "voltage": voltage,
            "percent": battery_percent(voltage),
            "estimated": True,
        }
        self.touch()

    def update_transform(self) -> None:
        try:
            transform: TransformStamped = self.tf_buffer.lookup_transform(
                "base_link", "arm5", rclpy.time.Time()
            )
        except TransformException:
            return
        translation = transform.transform.translation
        rotation = transform.transform.rotation
        self.data["end_effector"] = {
            "available": True,
            "frame": "arm5",
            "position_m": [round(translation.x, 3), round(translation.y, 3), round(translation.z, 3)],
            "orientation_deg": quaternion_to_euler(rotation.x, rotation.y, rotation.z, rotation.w),
        }
        self.touch()

    def write_cache(self) -> None:
        speech = self.data.get("speech", {})
        if isinstance(speech, dict):
            speech["speaking"] = time.time() < float(speech.get("speaking_until", 0))
        self.data["collector_alive"] = time.time()
        try:
            descriptor, temporary = tempfile.mkstemp(prefix="m3-telemetry-", dir="/tmp")
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, separators=(",", ":"))
            os.replace(temporary, CACHE)
        except OSError as error:
            self.get_logger().warning(f"Could not write telemetry cache: {error}")


def main() -> None:
    rclpy.init()
    node = TelemetryNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    except Exception:
        if rclpy.ok():
            raise
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()

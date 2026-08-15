#!/usr/bin/env python3
"""Collect live ROS 2 robot telemetry into a lightweight JSON cache."""

from __future__ import annotations

import json
import math
import os
import tempfile
import time
from collections import deque
from pathlib import Path

import rclpy
from geometry_msgs.msg import TransformStamped, Twist
from nav_msgs.msg import Odometry
from rclpy.duration import Duration
from rclpy.node import Node
from rcl_interfaces.msg import Log
from sensor_msgs.msg import JointState
from std_msgs.msg import Float32, String
from tf2_ros import Buffer, TransformException, TransformListener


CACHE = Path(os.environ.get("M3_TELEMETRY_CACHE", "/tmp/m3-dashboard-telemetry.json"))

# These are deliberately broad and conservative.  They turn the status text
# emitted by the existing robot stack into short-lived display cues; no new ROS
# subscriptions, inference loop, or control command is introduced.
ACTIVITY_KEYWORDS = {
    "alert": ("fatal", "error", "exception", "failed", "fault", "collision", "blocked", "emergency"),
    "gripping": ("grip", "grasp", "pick up", "picking up", "pickup", "pick-up", "close gripper", "release object"),
    "found": ("found", "detected", "recognised", "recognized", "target acquired", "object located"),
    "searching": ("search", "find", "looking for", "scan for", "track", "box", "cube", "shape", "object"),
}


def classify_activity(text: str, level: str = "info") -> tuple[str, float] | None:
    """Return a friendly live cue and a short lifetime for robot status text."""
    message = str(text).lower()
    if level in ("error", "fatal") or any(word in message for word in ACTIVITY_KEYWORDS["alert"]):
        return ("alert", 6.0)
    for state in ("gripping", "found", "searching"):
        if any(word in message for word in ACTIVITY_KEYWORDS[state]):
            return (state, 3.8 if state == "searching" else 3.0)
    return None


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


BATTERY_CURVE_3S_M3PRO = (
    # Calibrated for the M3 Pro's 3S pack under the normal light dashboard
    # load. Historical samples observed 10.28 V at the practical low end and
    # 12.65 V immediately after charge. This is an OCV estimate, not a fuel
    # gauge: voltage sags temporarily while the robot is working.
    (10.25, 0), (10.45, 3), (10.65, 6), (10.85, 10), (11.05, 18),
    (11.20, 30), (11.35, 43), (11.50, 55), (11.65, 68), (11.82, 78),
    (12.00, 86), (12.18, 92), (12.35, 96), (12.50, 99), (12.65, 100),
)


def battery_percent(voltage: float) -> int:
    """Estimate a calibrated M3 Pro 3S pack state from pack voltage."""
    curve = BATTERY_CURVE_3S_M3PRO
    if voltage <= curve[0][0]:
        return 0
    if voltage >= curve[-1][0]:
        return 100
    for (low_v, low_p), (high_v, high_p) in zip(curve, curve[1:]):
        if low_v <= voltage <= high_v:
            ratio = (voltage - low_v) / (high_v - low_v)
            return round(low_p + ratio * (high_p - low_p))
    return 0


class BatteryEstimator:
    """Reject brief ADC/load spikes before deriving a voltage-only SOC."""

    def __init__(self) -> None:
        self.samples: deque[float] = deque(maxlen=5)
        self.filtered_voltage: float | None = None

    def update(self, voltage: float) -> float | None:
        if not 8.5 <= voltage <= 13.2:
            return self.filtered_voltage
        self.samples.append(voltage)
        ordered = sorted(self.samples)
        median = ordered[len(ordered) // 2]
        if self.filtered_voltage is None:
            self.filtered_voltage = median
        else:
            # About half a second of smoothing at the 10 Hz ROS callback rate:
            # responsive after charging, stable through short motor-load dips.
            self.filtered_voltage += (median - self.filtered_voltage) * 0.18
        return self.filtered_voltage


class TelemetryNode(Node):
    def __init__(self) -> None:
        super().__init__("m3_dashboard_telemetry")
        self.data: dict[str, object] = {
            "collector_version": 8,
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
            "activity": {"state": "idle", "label": "READY", "sequence": 0, "until": 0},
            "events": {"sequence": 0, "values": []},
            "ros_graph": {"online": False, "nodes": 0, "names": [], "updated": 0},
        }
        self.battery_estimator = BatteryEstimator()
        self.previous_joints: list[float] = []
        self.tf_buffer = Buffer(cache_time=Duration(seconds=5))
        self.tf_listener = TransformListener(self.tf_buffer, self)
        self.create_subscription(JointState, "/arm_status/arm_joint", self.on_joints, 10)
        self.create_subscription(Odometry, "/odom_raw", self.on_odometry, 10)
        self.create_subscription(Twist, "/cmd_vel", self.on_command, 10)
        self.create_subscription(Float32, "/battery", self.on_battery, 10)
        self.create_subscription(String, "/tts", self.on_speech, 10)
        self.create_subscription(String, "/robot_mood", self.on_mood, 10)
        self.create_subscription(Log, "/rosout", self.on_rosout, 50)
        self.create_timer(0.25, self.update_transform)
        # A short cache interval lets the display react promptly without coupling
        # its animation frame rate to ROS callback timing.
        self.create_timer(2.0, self.update_ros_graph)
        self.create_timer(0.5, self.write_cache)

    def touch(self) -> None:
        self.data["updated"] = time.time()

    def add_event(self, source: str, text: str, level: str = "info", now: float | None = None) -> None:
        text = " ".join(str(text).split())[:280]
        if not text:
            return
        now = time.time() if now is None else now
        events = self.data.setdefault("events", {"sequence": 0, "values": []})
        values = events.setdefault("values", [])
        duplicate = next((
            event for event in reversed(values)
            if event.get("source") == source and event.get("text") == text
        ), None)
        if duplicate is not None:
            sequence = int(events.get("sequence", 0)) + 1
            events["sequence"] = sequence
            duplicate["sequence"] = sequence
            duplicate["timestamp"] = round(now, 3)
            duplicate["count"] = int(duplicate.get("count", 1)) + 1
            values.remove(duplicate)
            values.append(duplicate)
            return
        sequence = int(events.get("sequence", 0)) + 1
        events["sequence"] = sequence
        values.append({
            "sequence": sequence,
            "timestamp": round(now, 3),
            "source": source[:40],
            "level": level,
            "text": text,
            "count": 1,
        })
        del values[:-30]

    def set_activity(self, state: str, lifetime: float, label: str | None = None, now: float | None = None) -> None:
        now = time.time() if now is None else now
        previous = self.data.get("activity", {})
        sequence = int(previous.get("sequence", 0)) + 1 if isinstance(previous, dict) else 1
        labels = {
            "idle": "READY", "reaching": "ARM MOVING", "gripping": "GRIPPING",
            "searching": "SEARCHING", "found": "TARGET FOUND", "alert": "PLEASE CHECK",
        }
        self.data["activity"] = {"state": state, "label": label or labels.get(state, state.upper()), "sequence": sequence, "until": round(now + lifetime, 3)}

    def refresh_activity(self) -> None:
        activity = self.data.get("activity", {})
        if isinstance(activity, dict) and time.time() >= float(activity.get("until", 0)):
            self.data["activity"] = {**activity, "state": "idle", "label": "READY", "until": 0}

    def on_joints(self, message: JointState) -> None:
        values = []
        for index, position in enumerate(message.position[:6]):
            name = message.name[index] if index < len(message.name) else f"joint_{index + 1}"
            values.append({"name": name, "degrees": round(math.degrees(position), 1)})
        self.data["joints"] = {"available": bool(values), "values": values}
        degrees = [float(entry["degrees"]) for entry in values]
        if len(degrees) >= 6 and len(self.previous_joints) >= 6:
            deltas = [abs(value - previous) for value, previous in zip(degrees, self.previous_joints)]
            # The last servo is the gripper.  It gets a distinct expression;
            # other large arm movement reads as a reach toward a target.
            if deltas[5] >= 2.5:
                TelemetryNode.set_activity(self, "gripping", 1.8)
            elif max(deltas[:5]) >= 1.5:
                TelemetryNode.set_activity(self, "reaching", 1.3)
        self.previous_joints = degrees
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
        self.add_event("TTS", text, "speech", now)
        cue = classify_activity(text, "speech")
        if cue:
            TelemetryNode.set_activity(self, *cue, now=now)
        self.touch()

    def on_rosout(self, message: Log) -> None:
        severity = int(message.level)
        source = str(message.name or "ROS").strip("/") or "ROS"
        # Keep ordinary INFO chatter out of the visible message console, but
        # still let meaningful perception/action progress animate the Eyes.
        # This is what makes logs such as “searching for box” responsive even
        # when their ROS logger correctly uses INFO severity.
        if severity < 30:
            cue = classify_activity(message.msg, "info")
            if cue:
                TelemetryNode.set_activity(self, *cue)
                self.touch()
            return
        level = "fatal" if severity >= 50 else "error" if severity >= 40 else "warning"
        self.add_event(source, message.msg, level)
        cue = classify_activity(message.msg, level)
        if cue:
            TelemetryNode.set_activity(self, *cue)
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
        filtered_voltage = self.battery_estimator.update(voltage)
        if filtered_voltage is None:
            return
        self.data["battery"] = {
            "available": True,
            "voltage": voltage,
            "filtered_voltage": round(filtered_voltage, 3),
            "percent": battery_percent(filtered_voltage),
            "estimated": True,
            "calibration": "m3pro-3s-v2",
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

    def update_ros_graph(self) -> None:
        """Publish graph health from this existing ROS participant.

        This avoids launching a new ``ros2 node list`` process for every web
        status request, which was both slower and noticeably more CPU hungry.
        """
        names = sorted(
            f"{namespace.rstrip('/')}/{name}" if namespace != "/" else f"/{name}"
            for name, namespace in self.get_node_names_and_namespaces()
        )
        self.data["ros_graph"] = {
            "online": bool(names), "nodes": len(names), "names": names,
            "updated": time.time(),
        }

    def write_cache(self) -> None:
        speech = self.data.get("speech", {})
        if isinstance(speech, dict):
            speech["speaking"] = time.time() < float(speech.get("speaking_until", 0))
        self.refresh_activity()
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

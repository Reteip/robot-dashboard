#!/usr/bin/env python3
"""Collect live ROS 2 robot telemetry into a lightweight JSON cache."""

from __future__ import annotations

import json
import math
import os
import re
import struct
import subprocess
import tempfile
import threading
import time
import zlib
from collections import deque
from pathlib import Path

import rclpy
from action_msgs.msg import GoalStatus, GoalStatusArray
from geometry_msgs.msg import PoseWithCovarianceStamped, TransformStamped, Twist
from nav2_msgs.action import FollowWaypoints, NavigateToPose
from nav_msgs.msg import OccupancyGrid, Odometry, Path as NavigationPath
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from rcl_interfaces.msg import Log
from sensor_msgs.msg import CompressedImage, JointState
from std_msgs.msg import Bool, ColorRGBA, Float32, String
from tf2_ros import Buffer, TransformException, TransformListener


CACHE = Path(os.environ.get("M3_TELEMETRY_CACHE", "/tmp/m3-dashboard-telemetry.json"))
MAP_IMAGE = Path(os.environ.get("M3_MAP_IMAGE", "/tmp/m3-dashboard-map.png"))
TRACKING_IMAGE = Path(os.environ.get("M3_TRACKING_IMAGE", "/tmp/m3-dashboard-tracking.jpg"))
CAMERA_IMAGE = Path(os.environ.get("M3_CAMERA_IMAGE", "/tmp/m3-dashboard-camera.jpg"))
DASHBOARD_TTS_REQUEST_DIR = Path(os.environ.get("M3_DASHBOARD_TTS_REQUEST_DIR", "/tmp/m3-dashboard-tts-requests"))
DASHBOARD_MOTION_REQUEST_DIR = Path(os.environ.get("M3_DASHBOARD_MOTION_REQUEST_DIR", "/tmp/m3-dashboard-motion-requests"))
MOTION_INHIBIT_FILE = Path(os.environ.get(
    "M3_MOTION_INHIBIT_FILE", Path.home() / ".local/state/m3pro/services/motion-inhibit"
))
DASHBOARD_LIGHT_STATE = Path(os.environ.get(
    "M3_DASHBOARD_LIGHT_STATE", Path.home() / ".local/state/m3pro/dashboard-light.json"
))
LIGHT_PRESETS = {
    "auto": ([0, 0, 0], 255), "off": ([0, 0, 0], 255),
    "bright-white": ([255, 255, 255], 255),
    "warm-white": ([255, 190, 115], 255),
    "reading": ([255, 225, 175], 255), "amber": ([255, 95, 8], 255),
    "red": ([255, 0, 0], 255), "green": ([0, 255, 45], 255),
    "cyan": ([0, 190, 255], 255), "blue": ([20, 50, 255], 255),
    "flow": ([0, 64, 255], 101),
}

# Each phase is (linear_x m/s, angular_z rad/s, seconds). The red lunge travels
# 0.08 * 0.625 = 0.05 m forward, pauses, and returns the same nominal distance.
# Talking gestures are intentionally much smaller than either anger reaction.
MOTION_PROFILES = {
    "angry-wiggle": (
        (0.0, 0.22, 0.26), (0.0, -0.22, 0.52), (0.0, 0.22, 0.52),
        (0.0, -0.22, 0.52), (0.0, 0.22, 0.26),
    ),
    "red-lunge": ((0.08, 0.0, 0.625), (0.0, 0.0, 0.15), (-0.08, 0.0, 0.625)),
    "talk-rock": ((0.0, 0.18, 0.24), (0.0, -0.18, 0.48), (0.0, 0.18, 0.24)),
    "talk-recoil": ((-0.045, 0.0, 0.22), (0.0, 0.0, 0.10), (0.045, 0.0, 0.22), (0.0, 0.0, 0.20)),
    "hiccup-jolt": ((0.06, 0.0, 0.08), (-0.06, 0.0, 0.08)),
    "wake-stretch": (
        (0.0, 0.18, 0.35), (0.0, -0.18, 0.70), (0.0, 0.18, 0.35),
        (0.05, 0.0, 0.30), (-0.05, 0.0, 0.30),
    ),
}
ANGRY_WIGGLE_PHASES = tuple((angular, duration) for _, angular, duration in MOTION_PROFILES["angry-wiggle"])
MOTION_COOLDOWN_SECONDS = 1.0
MOTION_REQUEST_MAX_AGE_SECONDS = 10.0
TALK_MOTION_MAX_SECONDS = 10.0


def angry_wiggle_velocity(elapsed: float) -> float | None:
    """Return angular velocity for a wiggle instant, or None when complete."""
    cursor = 0.0
    for velocity, duration in ANGRY_WIGGLE_PHASES:
        cursor += duration
        if elapsed < cursor:
            return velocity
    return None


def motion_velocity(action: str, elapsed: float) -> tuple[float, float] | None:
    """Return (linear, angular) for a named gesture, or None when complete."""
    cursor = 0.0
    for linear, angular, duration in MOTION_PROFILES[action]:
        cursor += duration
        if elapsed < cursor:
            return linear, angular
    return None


def motion_profile_duration(action: str) -> float:
    return sum(duration for _, _, duration in MOTION_PROFILES[action])


def occupancy_grid_png(values: list[int], width: int, height: int, max_dimension: int = 640) -> tuple[bytes, int, int]:
    """Render a ROS occupancy grid as a compact, display-oriented RGB PNG."""
    if width <= 0 or height <= 0 or len(values) < width * height:
        raise ValueError("Invalid occupancy grid dimensions")
    stride = max(1, math.ceil(max(width, height) / max_dimension))
    output_width = math.ceil(width / stride)
    output_height = math.ceil(height / stride)
    rows = bytearray()
    for output_y in range(output_height):
        # ROS grids start at the lower-left; image rows start at the top-left.
        source_y = height - 1 - min(height - 1, output_y * stride)
        rows.append(0)  # PNG filter: None
        for output_x in range(output_width):
            value = int(values[source_y * width + min(width - 1, output_x * stride)])
            if value < 0:
                color = (8, 25, 37)
            elif value >= 65:
                color = (18, 65, 88)
            else:
                shade = max(112, 236 - value * 2)
                color = (shade, min(246, shade + 10), min(252, shade + 16))
            rows.extend(color)

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", output_width, output_height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b"")
    return png, output_width, output_height


def occupancy_frontiers(
    values: list[int],
    width: int,
    height: int,
    resolution: float,
    origin: tuple[float, float, float],
    min_cluster_size: int = 8,
    max_markers: int = 40,
) -> list[dict[str, object]]:
    """Return bounded map-frame centroids of meaningful free/unknown boundaries."""
    if width < 3 or height < 3 or len(values) < width * height:
        return []
    neighbors = (
        (-1, -1), (-1, 0), (-1, 1),
        (0, -1), (0, 1),
        (1, -1), (1, 0), (1, 1),
    )
    frontier_cells: set[tuple[int, int]] = set()
    for y in range(1, height - 1):
        for x in range(1, width - 1):
            if values[y * width + x] != 0:
                continue
            if any(values[(y + dy) * width + x + dx] == -1 for dx, dy in neighbors):
                frontier_cells.add((x, y))

    visited: set[tuple[int, int]] = set()
    clusters: list[list[tuple[int, int]]] = []
    for start in frontier_cells:
        if start in visited:
            continue
        cluster: list[tuple[int, int]] = []
        queue = deque([start])
        visited.add(start)
        while queue:
            cell = queue.popleft()
            cluster.append(cell)
            for dx, dy in neighbors:
                neighbor = (cell[0] + dx, cell[1] + dy)
                if neighbor in frontier_cells and neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
        if len(cluster) >= min_cluster_size:
            clusters.append(cluster)

    origin_x, origin_y, origin_yaw = origin
    cos_yaw, sin_yaw = math.cos(origin_yaw), math.sin(origin_yaw)
    markers = []
    for cluster in sorted(clusters, key=len, reverse=True)[:max_markers]:
        cell_x = sum(cell[0] for cell in cluster) / len(cluster) + 0.5
        cell_y = sum(cell[1] for cell in cluster) / len(cluster) + 0.5
        local_x, local_y = cell_x * resolution, cell_y * resolution
        markers.append({
            "x": round(origin_x + cos_yaw * local_x - sin_yaw * local_y, 3),
            "y": round(origin_y + sin_yaw * local_x + cos_yaw * local_y, 3),
            "size": len(cluster),
        })
    return markers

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


# Kept in step with the M3Pro_navigation localization gate defaults, so what
# the dashboard calls "lost" is exactly what refuses to drive.
LOCALIZATION_POSITION_STD_LIMIT = 0.35
LOCALIZATION_YAW_STD_LIMIT = 0.35


BATTERY_CURVE_3S_M3PRO = (
    # Calibrated for the M3 Pro's 3S pack under the normal light dashboard
    # load. Historical samples observed 10.28 V at the practical low end and
    # 12.65 V immediately after charge. This is an OCV estimate, not a fuel
    # gauge: voltage sags temporarily while the robot is working.
    (10.25, 0), (10.45, 3), (10.65, 6), (10.85, 10), (11.05, 18),
    (11.20, 30), (11.35, 43), (11.50, 55), (11.65, 68), (11.82, 78),
    (12.00, 86), (12.18, 92), (12.35, 96), (12.50, 99), (12.65, 100),
)

BATTERY_CURVE_3S_WHEELTEC = (
    # Wheeltec E351S 3S LiPo: 10.8V (empty) to 12.6V (full).
    # Standard 3S OCV curve with adjusted endpoints.
    (10.8, 0), (11.0, 5), (11.2, 15), (11.4, 25), (11.6, 35),
    (11.8, 50), (12.0, 65), (12.2, 80), (12.4, 90), (12.6, 100),
)

VDD_IN_TO_BATTERY_HEALTH = (
    # VDD_IN rail voltage (measured at 5V regulator input) reflects battery health.
    # When battery is weak, the boost converter can't maintain 19V properly,
    # causing VDD_IN to drop. This curve maps VDD_IN to estimated battery health.
    # VDD_IN range: 5.0V (battery dead) to 5.2V+ (battery good)
    (5.0, 0),      # Dead battery: boost converter can't maintain 19V
    (5.05, 10),    # Very weak battery: charging needed soon
    (5.1, 30),     # Weak battery: consider charging
    (5.15, 65),    # Fair battery: still usable
    (5.2, 100),    # Good battery: full charge or new
)


def jpeg_dimensions(payload: bytes) -> tuple[int, int]:
    """Read JPEG dimensions without adding an image-decoding dependency."""
    if len(payload) < 4 or payload[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG image")
    offset = 2
    sof_markers = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                   0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
    while offset + 8 <= len(payload):
        if payload[offset] != 0xFF:
            offset += 1
            continue
        marker = payload[offset + 1]
        offset += 2
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            continue
        length = int.from_bytes(payload[offset:offset + 2], "big")
        if length < 2 or offset + length > len(payload):
            break
        if marker in sof_markers:
            height = int.from_bytes(payload[offset + 3:offset + 5], "big")
            width = int.from_bytes(payload[offset + 5:offset + 7], "big")
            if width > 0 and height > 0:
                return width, height
        offset += length
    raise ValueError("JPEG dimensions unavailable")


class DisplayWakeController:
    """Wake X11/DPMS for robot work and observe the desktop standby state."""

    def __init__(self, logger, interval: float = 15.0, probe_interval: float = 5.0) -> None:
        self.logger = logger
        self.interval = interval
        self.probe_interval = probe_interval
        self.last_wake = 0.0
        self.last_probe = 0.0
        self.wake_in_flight = False
        self.probe_in_flight = False
        self.standby = False
        self.idle_timeout_seconds = 480
        self.timeout_checked = False
        self.lock = threading.Lock()
        self.failure_reported = False
        self.probe_failure_reported = False

    def update(self, active: bool) -> None:
        now = time.monotonic()
        with self.lock:
            if active:
                # Robot activity always wakes both the panel and its companion
                # light, irrespective of how long the desktop has been idle.
                self.standby = False
                if self.wake_in_flight or now - self.last_wake < self.interval:
                    return
                self.last_wake = now
                self.wake_in_flight = True
                threading.Thread(
                    target=self._wake, name="dashboard-display-wake", daemon=True).start()
                return
            if self.probe_in_flight or now - self.last_probe < self.probe_interval:
                return
            self.last_probe = now
            self.probe_in_flight = True
        threading.Thread(
            target=self._probe_standby, name="dashboard-display-probe", daemon=True).start()

    def is_standby(self) -> bool:
        with self.lock:
            return self.standby

    @staticmethod
    def _environment() -> dict[str, str]:
        environment = dict(os.environ)
        environment.setdefault("DISPLAY", ":0")
        environment.setdefault("XAUTHORITY", f"/run/user/{os.getuid()}/gdm/Xauthority")
        return environment

    def _wake(self) -> None:
        environment = self._environment()
        try:
            for command in (["xset", "s", "reset"], ["xset", "dpms", "force", "on"]):
                result = subprocess.run(
                    command, env=environment, capture_output=True, text=True,
                    timeout=2, check=False,
                )
                if result.returncode:
                    raise RuntimeError((result.stderr or result.stdout or "xset failed").strip())
            self.failure_reported = False
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            if not self.failure_reported:
                self.logger.warning(
                    f"Could not wake dashboard display; robot work continues headlessly: {error}")
                self.failure_reported = True
        finally:
            with self.lock:
                self.wake_in_flight = False

    def _probe_standby(self) -> None:
        """Read actual GNOME idle time and DPMS state without blocking ROS."""
        environment = self._environment()
        try:
            if not self.timeout_checked:
                result = subprocess.run(
                    ["gsettings", "get", "org.gnome.desktop.session", "idle-delay"],
                    env=environment, capture_output=True, text=True, timeout=2, check=False,
                )
                timeout_match = re.search(r"uint\d+\s+(\d+)", result.stdout) if result.returncode == 0 else None
                if timeout_match and int(timeout_match.group(1)) > 0:
                    self.idle_timeout_seconds = int(timeout_match.group(1))
                self.timeout_checked = True

            idle_result = subprocess.run(
                [
                    "gdbus", "call", "--session",
                    "--dest", "org.gnome.Mutter.IdleMonitor",
                    "--object-path", "/org/gnome/Mutter/IdleMonitor/Core",
                    "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime",
                ],
                env=environment, capture_output=True, text=True, timeout=2, check=False,
            )
            idle_match = re.search(r"uint\d+\s+(\d+)", idle_result.stdout) if idle_result.returncode == 0 else None

            dpms_result = subprocess.run(
                ["xset", "q"], env=environment, capture_output=True, text=True,
                timeout=2, check=False,
            )
            monitor_off = dpms_result.returncode == 0 and "Monitor is Off" in dpms_result.stdout
            if idle_match is None and dpms_result.returncode != 0:
                raise RuntimeError("GNOME idle monitor and X11 DPMS state are unavailable")

            idle_seconds = int(idle_match.group(1)) / 1000.0 if idle_match else 0.0
            standby = monitor_off or (
                self.idle_timeout_seconds > 0 and idle_seconds >= self.idle_timeout_seconds)
            with self.lock:
                self.standby = standby
            self.probe_failure_reported = False
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            if not self.probe_failure_reported:
                self.logger.warning(f"Could not determine dashboard display standby state: {error}")
                self.probe_failure_reported = True
        finally:
            with self.lock:
                self.probe_in_flight = False


def battery_percent(voltage: float, curve: tuple[tuple[float, int], ...] = BATTERY_CURVE_3S_M3PRO) -> int:
    """Estimate battery state-of-charge from pack voltage using a calibration curve."""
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

    def __init__(self, min_voltage: float = 8.5, max_voltage: float = 13.2) -> None:
        self.min_voltage = min_voltage
        self.max_voltage = max_voltage
        self.samples: deque[float] = deque(maxlen=5)
        self.filtered_voltage: float | None = None

    def update(self, voltage: float) -> float | None:
        if not self.min_voltage <= voltage <= self.max_voltage:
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
            "collector_version": 14,
            "updated": 0,
            "joints": {"available": False, "values": []},
            "end_effector": {"available": False, "frame": "arm5"},
            "motion": {"available": False, "linear_mps": 0.0, "angular_dps": 0.0},
            "command": {
                "available": False, "sequence": 0, "received": 0,
                "active": False, "linear_x": 0.0, "linear_y": 0.0, "angular_z": 0.0,
            },
            "battery": {"available": False, "voltage": None, "percent": None, "estimated": True},
            "host_battery": {"available": False, "voltage": None, "percent": None, "estimated": True},
            "map": {"available": False, "sequence": 0},
            "tracking": {
                "active": False, "available": False, "fresh": False,
                "sequence": 0, "received": 0, "width": 0, "height": 0,
            },
            "camera": {
                "available": False, "fresh": False,
                "sequence": 0, "received": 0, "width": 0, "height": 0,
            },
            "explore": {
                "available": False, "fresh": False, "state": "STOPPED",
                "reason": "exploration is not running", "received": 0,
                "goals_reached": 0, "meaningful_frontiers": 0,
            },
            "display_activity": {"active": False, "kind": "idle", "sequence": 0, "started": 0},
            "light": {
                "available": True, "preset": "auto", "label": "Voice reactive",
                "brightness": 100, "manual": False, "standby": False,
            },
            "map_pose": {"available": False},
            "localization": {
                "available": False, "quality": "unknown", "trusted": False,
                "x_std": None, "y_std": None, "yaw_std": None, "updated": 0,
                "reason": "AMCL is not running",
            },
            "navigation": {
                "available": False, "state": "idle", "label": "IDLE",
                "action": "", "current_waypoint": 0, "distance_remaining_m": None,
                "estimated_seconds": None, "recoveries": 0, "updated": 0,
            },
            "navigation_path": {"available": False, "sequence": 0, "points": []},
            "navigation_local_path": {"available": False, "sequence": 0, "points": []},
            "speech": {"available": True, "text": "", "speaking": False, "started": 0, "state": "idle", "state_updated": 0},
            "mood": {"available": False, "name": "default", "sequence": 0, "received": 0},
            "activity": {"state": "idle", "label": "READY", "sequence": 0, "until": 0},
            "events": {"sequence": 0, "values": []},
            "ros_graph": {"online": False, "nodes": 0, "names": [], "updated": 0},
        }
        self.battery_estimator = BatteryEstimator()  # Robot battery (3S M3Pro)
        self.host_battery_estimator = BatteryEstimator(min_voltage=4.9, max_voltage=5.3)  # VDD_IN proxy (5.0-5.2V healthy range)
        self.previous_joints: list[float] = []
        self.wiggle_started: float | None = None
        self.wiggle_action = ""
        self.wiggle_last_finished = -MOTION_COOLDOWN_SECONDS
        self.wiggle_expected_linear = 0.0
        self.wiggle_expected_angular = 0.0
        self.followup_context = ""
        self.followup_armed_at = 0.0
        self.followup_seen_speaking = False
        self.light_state_mtime = -1.0
        self.light_last_publish = -1.0
        self.light_auto_reset_pending = False
        self.light_standby = False
        self.camera_last_cache = -1.0
        self.camera_last_warning = -30.0
        self.display_wake = DisplayWakeController(self.get_logger())
        self.tf_buffer = Buffer(cache_time=Duration(seconds=5))
        self.tf_listener = TransformListener(self.tf_buffer, self)
        self.create_subscription(JointState, "/arm_status/arm_joint", self.on_joints, 10)
        self.create_subscription(Odometry, "/odom_raw", self.on_odometry, 10)
        # Map servers publish the occupancy grid as transient-local data,
        # commonly only once after activation. Matching that durability lets
        # the dashboard receive the saved map even when telemetry started
        # before Nav2 (or reconnects after the map was published).
        map_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        self.create_subscription(OccupancyGrid, "/map", self.on_map, map_qos)
        self.create_subscription(NavigationPath, "/plan", self.on_navigation_path, 10)
        self.create_subscription(NavigationPath, "/local_plan", self.on_navigation_local_path, 10)
        self.create_subscription(GoalStatusArray, "/navigate_to_pose/_action/status", lambda message: self.on_navigation_status(message, "goal"), 10)
        self.create_subscription(GoalStatusArray, "/follow_waypoints/_action/status", lambda message: self.on_navigation_status(message, "waypoints"), 10)
        self.create_subscription(NavigateToPose.Impl.FeedbackMessage, "/navigate_to_pose/_action/feedback", self.on_goal_feedback, 10)
        self.create_subscription(FollowWaypoints.Impl.FeedbackMessage, "/follow_waypoints/_action/feedback", self.on_waypoint_feedback, 10)
        self.create_subscription(Twist, "/cmd_vel", self.on_command, 10)
        self.create_subscription(PoseWithCovarianceStamped, "/amcl_pose", self.on_amcl_pose, 10)
        self.create_subscription(Float32, "/battery", self.on_battery, 10)
        self.create_subscription(Float32, "/host_battery", self.on_host_battery, 10)
        self.create_subscription(String, "/tts", self.on_speech, 10)
        self.create_subscription(String, "/voice_speech", self.on_speech, 10)
        self.create_subscription(String, "/voice_state", self.on_voice_state, 10)
        self.create_subscription(String, "/robot_mood", self.on_mood, 10)
        explore_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST, depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        self.create_subscription(String, "/explore/status", self.on_explore_status, explore_qos)
        self.create_subscription(Log, "/rosout", self.on_rosout, 50)
        tracking_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST, depth=1,
            reliability=ReliabilityPolicy.BEST_EFFORT,
        )
        tracking_state_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST, depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        self.create_subscription(
            CompressedImage, "/tracking/image_annotated/compressed",
            self.on_tracking_image, tracking_qos)
        self.create_subscription(
            CompressedImage, "/camera/color/image_raw/compressed",
            self.on_camera_image, tracking_qos)
        self.create_subscription(Bool, "/tracking/active", self.on_tracking_active, tracking_state_qos)
        self.dashboard_tts_pub = self.create_publisher(String, "/tts", 10)
        self.dashboard_followup_pub = self.create_publisher(String, "/dashboard_followup", 10)
        self.dashboard_motion_pub = self.create_publisher(Twist, "/cmd_vel", 10)
        self.dashboard_light_pub = self.create_publisher(ColorRGBA, "/rgb", 10)
        self.create_timer(0.1, self.forward_dashboard_tts)
        self.create_timer(0.05, self.update_angry_wiggle)
        self.create_timer(0.25, self.update_dashboard_light)
        self.create_timer(0.25, self.update_transform)
        # A short cache interval lets the display react promptly without coupling
        # its animation frame rate to ROS callback timing.
        self.create_timer(2.0, self.update_ros_graph)
        self.create_timer(0.5, self.write_cache)

    def touch(self) -> None:
        self.data["updated"] = time.time()

    def forward_dashboard_tts(self) -> None:
        """Forward local dashboard speech requests from this persistent ROS node."""
        if not DASHBOARD_TTS_REQUEST_DIR.is_dir():
            return
        for request_path in sorted(DASHBOARD_TTS_REQUEST_DIR.glob("*.json"))[:4]:
            try:
                request = json.loads(request_path.read_text(encoding="utf-8"))
                text = str(request.get("text", "")).strip()
                if text:
                    controls = ",".join(filter(None, (
                        str(request.get("style", "")).strip(),
                        str(request.get("effect", "")).strip(),
                        "replace" if bool(request.get("replace_pending")) else "",
                    )))
                    payload = f"[[{controls}]]{text}" if controls else text
                    self.dashboard_tts_pub.publish(String(data=payload))
                    if bool(request.get("listen_after")):
                        self.followup_context = text
                        self.followup_armed_at = time.monotonic()
                        self.followup_seen_speaking = False
                request_path.unlink(missing_ok=True)
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
                self.get_logger().warning(f"Could not forward dashboard TTS request: {error}")

    def publish_dashboard_light(self, rgb: list[int], alpha: int, brightness: int) -> None:
        scale = max(5, min(100, brightness)) / 100.0
        message = ColorRGBA()
        message.r = float(rgb[0] * scale)
        message.g = float(rgb[1] * scale)
        message.b = float(rgb[2] * scale)
        message.a = float(alpha)
        self.dashboard_light_pub.publish(message)
        self.light_last_publish = time.monotonic()

    def update_dashboard_light(self) -> None:
        """Apply presets, turning the strip off while the display is asleep."""
        try:
            modified = DASHBOARD_LIGHT_STATE.stat().st_mtime
            if modified != self.light_state_mtime:
                selection = json.loads(DASHBOARD_LIGHT_STATE.read_text(encoding="utf-8"))
                preset = str(selection.get("preset", "auto"))
                if preset not in LIGHT_PRESETS:
                    raise ValueError("unknown preset")
                brightness = max(5, min(100, int(selection.get("brightness", 100))))
                self.data["light"] = {
                    "available": True, "preset": preset,
                    "label": str(selection.get("label", preset)),
                    "brightness": brightness, "manual": preset != "auto",
                    "standby": bool(getattr(self, "light_standby", False)),
                }
                self.light_state_mtime = modified
                self.light_last_publish = -1.0
                self.light_auto_reset_pending = preset == "auto"
                self.touch()
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
            self.get_logger().warning(f"Could not read dashboard light state: {error}")

        light = self.data.get("light", {})
        if not isinstance(light, dict):
            return
        display_activity = self.data.get("display_activity", {})
        robot_active = isinstance(display_activity, dict) and bool(display_activity.get("active"))
        display_wake = getattr(self, "display_wake", None)
        standby = bool(display_wake and display_wake.is_standby() and not robot_active)
        previous_standby = bool(getattr(self, "light_standby", False))
        light["standby"] = standby
        if standby != previous_standby:
            self.light_standby = standby
            self.light_last_publish = -1.0
            if not standby and str(light.get("preset", "auto")) == "auto":
                self.light_auto_reset_pending = True
            self.touch()
        if standby:
            if time.monotonic() - self.light_last_publish >= 2.0:
                self.publish_dashboard_light([0, 0, 0], 255, 100)
            return

        speech = self.data.get("speech", {})
        voice_busy = isinstance(speech, dict) and speech.get("state") in {"listening", "processing", "speaking"}
        if voice_busy:
            return
        preset = str(light.get("preset", "auto"))
        if preset == "auto":
            if self.light_auto_reset_pending:
                # Release a firmware effect and return the voice-idle strip to off.
                self.publish_dashboard_light([0, 0, 0], 100, 100)
                self.publish_dashboard_light([0, 0, 0], 255, 100)
                self.light_auto_reset_pending = False
            return
        if time.monotonic() - self.light_last_publish >= 2.0:
            rgb, alpha = LIGHT_PRESETS[preset]
            self.publish_dashboard_light(rgb, alpha, int(light.get("brightness", 100)))

    def publish_wiggle_velocity(self, angular_z: float, linear_x: float = 0.0) -> None:
        command = Twist()
        command.linear.x = linear_x
        command.angular.z = angular_z
        self.wiggle_expected_linear = linear_x
        self.wiggle_expected_angular = angular_z
        self.dashboard_motion_pub.publish(command)

    def stop_angry_wiggle(self) -> None:
        if self.wiggle_started is None:
            return
        self.publish_wiggle_velocity(0.0)
        self.wiggle_started = None
        self.wiggle_action = ""
        self.wiggle_last_finished = time.monotonic()

    def robot_is_stationary_for_wiggle(self) -> bool:
        motion = self.data.get("motion", {})
        command = self.data.get("command", {})
        navigation = self.data.get("navigation", {})
        if isinstance(navigation, dict) and navigation.get("state") in {"navigating", "running", "active"}:
            return False
        if isinstance(motion, dict) and (
            abs(float(motion.get("linear_mps", 0))) > 0.015
            or abs(float(motion.get("angular_dps", 0))) > 1.5
        ):
            return False
        if isinstance(command, dict) and command.get("active") and time.time() - float(command.get("received", 0)) < 0.7:
            return False
        return True

    def update_angry_wiggle(self) -> None:
        """Consume one local request and run a guarded, cancellable pulse."""
        now = time.monotonic()
        if MOTION_INHIBIT_FILE.exists():
            self.stop_angry_wiggle()
            if DASHBOARD_MOTION_REQUEST_DIR.is_dir():
                for request_path in DASHBOARD_MOTION_REQUEST_DIR.glob("*.json"):
                    request_path.unlink(missing_ok=True)
            return
        if self.wiggle_started is not None:
            elapsed = now - self.wiggle_started
            if self.wiggle_action.startswith("talk-"):
                speech = self.data.get("speech", {})
                speaking = isinstance(speech, dict) and speech.get("state") == "speaking"
                velocity = motion_velocity(
                    self.wiggle_action,
                    elapsed % motion_profile_duration(self.wiggle_action),
                ) if speaking and elapsed < TALK_MOTION_MAX_SECONDS else None
            else:
                velocity = motion_velocity(self.wiggle_action, elapsed)
            if velocity is None:
                self.stop_angry_wiggle()
            else:
                self.publish_wiggle_velocity(velocity[1], velocity[0])
            return
        if now - self.wiggle_last_finished < MOTION_COOLDOWN_SECONDS:
            return
        if not DASHBOARD_MOTION_REQUEST_DIR.is_dir():
            return
        request_paths = sorted(DASHBOARD_MOTION_REQUEST_DIR.glob("*.json"))
        if not request_paths:
            return
        candidates = []
        priorities = {"red-lunge": 4, "angry-wiggle": 3, "wake-stretch": 3, "hiccup-jolt": 2, "talk-rock": 1, "talk-recoil": 1}
        for request_path in request_paths:
            try:
                request = json.loads(request_path.read_text(encoding="utf-8"))
                action = str(request.get("action", ""))
                age = time.time() - float(request.get("created", time.time()))
                max_age = min(float(request.get("max_age", MOTION_REQUEST_MAX_AGE_SECONDS)), MOTION_REQUEST_MAX_AGE_SECONDS)
                if action not in MOTION_PROFILES or age > max_age:
                    request_path.unlink(missing_ok=True)
                    continue
                candidates.append((priorities[action], request_path, request))
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
                request_path.unlink(missing_ok=True)
                self.get_logger().warning(f"Could not read dashboard motion request: {error}")
        if not candidates:
            return
        _, request_path, request = max(candidates, key=lambda candidate: (candidate[0], -request_paths.index(candidate[1])))
        speech = self.data.get("speech", {})
        if request.get("wait_for_speaking") and not (isinstance(speech, dict) and speech.get("state") == "speaking"):
            return
        request_path.unlink(missing_ok=True)
        if not self.robot_is_stationary_for_wiggle():
            return
        action = str(request["action"])
        self.wiggle_started = now
        self.wiggle_action = action
        linear, angular, _ = MOTION_PROFILES[action][0]
        self.publish_wiggle_velocity(angular, linear)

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

    def refresh_navigation(self) -> None:
        navigation = self.data.get("navigation", {})
        if not isinstance(navigation, dict) or not navigation.get("available"):
            return
        age = time.time() - float(navigation.get("updated", 0))
        state = str(navigation.get("state", "idle"))
        if state in ("succeeded", "canceled", "failed") and age >= 15:
            self.data["navigation"] = {
                **navigation, "state": "idle", "label": "READY FOR TARGET",
                "action": "", "distance_remaining_m": None,
                "estimated_seconds": None, "updated": round(time.time(), 3),
            }
        elif state in ("accepted", "navigating", "canceling") and age >= 6:
            self.data["navigation"] = {
                **navigation, "available": False, "state": "unknown",
                "label": "NAVIGATION STATUS LOST", "updated": round(time.time(), 3),
            }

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

    def on_map(self, message: OccupancyGrid) -> None:
        width, height = int(message.info.width), int(message.info.height)
        origin_yaw = math.radians(quaternion_to_euler(
            message.info.origin.orientation.x, message.info.origin.orientation.y,
            message.info.origin.orientation.z, message.info.origin.orientation.w,
        )[2])
        frontiers = occupancy_frontiers(
            message.data,
            width,
            height,
            float(message.info.resolution),
            (
                float(message.info.origin.position.x),
                float(message.info.origin.position.y),
                origin_yaw,
            ),
        )
        try:
            png, image_width, image_height = occupancy_grid_png(message.data, width, height)
            descriptor, temporary = tempfile.mkstemp(prefix="m3-map-", suffix=".png", dir=str(MAP_IMAGE.parent))
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(png)
            os.replace(temporary, MAP_IMAGE)
        except (OSError, ValueError) as error:
            self.get_logger().warning(f"Could not render occupancy map: {error}")
            return
        previous = self.data.get("map", {})
        sequence = int(previous.get("sequence", 0)) + 1 if isinstance(previous, dict) else 1
        self.data["map"] = {
            "available": True,
            "sequence": sequence,
            "received": round(time.time(), 3),
            "frame": str(message.header.frame_id or "map"),
            "width": width,
            "height": height,
            "image_width": image_width,
            "image_height": image_height,
            "resolution_m": round(float(message.info.resolution), 4),
            "size_m": [round(width * float(message.info.resolution), 2), round(height * float(message.info.resolution), 2)],
            "origin": [
                round(float(message.info.origin.position.x), 4),
                round(float(message.info.origin.position.y), 4),
                round(origin_yaw, 6),
            ],
            "frontiers": frontiers,
        }
        self.touch()

    def on_tracking_active(self, message: Bool) -> None:
        tracking = dict(self.data.get("tracking", {}))
        tracking["active"] = bool(message.data)
        if not message.data:
            tracking["fresh"] = False
        self.data["tracking"] = tracking
        self.touch()

    def on_tracking_image(self, message: CompressedImage) -> None:
        payload = bytes(message.data)
        try:
            width, height = jpeg_dimensions(payload)
            descriptor, temporary = tempfile.mkstemp(
                prefix="m3-tracking-", suffix=".jpg", dir=str(TRACKING_IMAGE.parent))
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(payload)
            os.replace(temporary, TRACKING_IMAGE)
        except (OSError, ValueError) as error:
            self.get_logger().warning(f"Could not cache annotated tracking frame: {error}")
            return
        previous = self.data.get("tracking", {})
        sequence = int(previous.get("sequence", 0)) + 1 if isinstance(previous, dict) else 1
        self.data["tracking"] = {
            **(previous if isinstance(previous, dict) else {}),
            "available": True, "fresh": True, "sequence": sequence,
            "received": round(time.time(), 3), "width": width, "height": height,
        }
        self.touch()

    def on_camera_image(self, message: CompressedImage) -> None:
        now = time.monotonic()
        if now - self.camera_last_cache < 0.5:
            return
        self.camera_last_cache = now
        payload = bytes(message.data)
        try:
            width, height = jpeg_dimensions(payload)
            descriptor, temporary = tempfile.mkstemp(
                prefix="m3-camera-", suffix=".jpg", dir=str(CAMERA_IMAGE.parent))
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(payload)
            os.replace(temporary, CAMERA_IMAGE)
        except (OSError, ValueError) as error:
            if now - self.camera_last_warning >= 30.0:
                self.get_logger().warning(f"Could not cache camera frame: {error}")
                self.camera_last_warning = now
            return
        previous = self.data.get("camera", {})
        sequence = int(previous.get("sequence", 0)) + 1 if isinstance(previous, dict) else 1
        self.data["camera"] = {
            "available": True, "fresh": True, "sequence": sequence,
            "received": round(time.time(), 3), "width": width, "height": height,
            "source": "rgb",
        }
        self.touch()

    def on_navigation_path(self, message: NavigationPath) -> None:
        TelemetryNode.store_navigation_path(self, message, "navigation_path")

    def on_navigation_local_path(self, message: NavigationPath) -> None:
        TelemetryNode.store_navigation_path(self, message, "navigation_local_path")

    def store_navigation_path(self, message: NavigationPath, key: str) -> None:
        poses = message.poses
        # Long plans can contain thousands of controller-resolution poses. A
        # bounded sample preserves the route shape without bloating the cache.
        stride = max(1, math.ceil(len(poses) / 180))
        source_frame = str(message.header.frame_id or "map").lstrip("/")
        transform = None
        if source_frame != "map":
            try:
                transform = self.tf_buffer.lookup_transform("map", source_frame, rclpy.time.Time())
            except TransformException:
                return

        def map_point(item: object) -> list[float]:
            x, y = float(item.pose.position.x), float(item.pose.position.y)
            if transform is not None:
                translation, rotation = transform.transform.translation, transform.transform.rotation
                yaw = math.radians(quaternion_to_euler(rotation.x, rotation.y, rotation.z, rotation.w)[2])
                x, y = (
                    float(translation.x) + math.cos(yaw) * x - math.sin(yaw) * y,
                    float(translation.y) + math.sin(yaw) * x + math.cos(yaw) * y,
                )
            return [round(x, 3), round(y, 3)]

        points = [map_point(item) for item in poses[::stride]]
        last_point = map_point(poses[-1]) if poses else None
        if last_point is not None and (not points or points[-1] != last_point):
            points.append(last_point)
        previous = self.data.get(key, {})
        sequence = int(previous.get("sequence", 0)) + 1 if isinstance(previous, dict) else 1
        self.data[key] = {
            "available": bool(points), "sequence": sequence,
            "frame": "map", "source_frame": source_frame, "points": points,
            "updated": round(time.time(), 3),
        }
        self.touch()

    @staticmethod
    def navigation_status_name(status: int) -> tuple[str, str]:
        return {
            GoalStatus.STATUS_ACCEPTED: ("accepted", "GOAL ACCEPTED"),
            GoalStatus.STATUS_EXECUTING: ("navigating", "NAVIGATING"),
            GoalStatus.STATUS_CANCELING: ("canceling", "CANCELING"),
            GoalStatus.STATUS_SUCCEEDED: ("succeeded", "GOAL REACHED"),
            GoalStatus.STATUS_CANCELED: ("canceled", "CANCELED"),
            GoalStatus.STATUS_ABORTED: ("failed", "NAVIGATION FAILED"),
        }.get(status, ("idle", "IDLE"))

    def on_navigation_status(self, message: GoalStatusArray, action: str) -> None:
        if not message.status_list:
            return
        # Prefer the most recent active goal, otherwise the last terminal goal.
        active = [entry for entry in message.status_list if entry.status in (
            GoalStatus.STATUS_ACCEPTED, GoalStatus.STATUS_EXECUTING, GoalStatus.STATUS_CANCELING,
        )]
        entry = (active or list(message.status_list))[-1]
        state, label = self.navigation_status_name(int(entry.status))
        previous = self.data.get("navigation", {})
        self.data["navigation"] = {
            **(previous if isinstance(previous, dict) else {}),
            "available": True, "state": state, "label": label,
            "action": action, "updated": round(time.time(), 3),
        }
        if state in ("succeeded", "canceled", "failed"):
            for key in ("navigation_path", "navigation_local_path"):
                previous_path = self.data.get(key, {})
                self.data[key] = {
                    "available": False,
                    "sequence": int(previous_path.get("sequence", 0)) + 1 if isinstance(previous_path, dict) else 1,
                    "points": [], "updated": round(time.time(), 3),
                }
        self.touch()

    def on_goal_feedback(self, message: object) -> None:
        feedback = message.feedback
        remaining = feedback.estimated_time_remaining
        previous = self.data.get("navigation", {})
        self.data["navigation"] = {
            **(previous if isinstance(previous, dict) else {}),
            "available": True, "state": "navigating", "label": "NAVIGATING",
            "action": "goal", "distance_remaining_m": round(float(feedback.distance_remaining), 2),
            "estimated_seconds": int(remaining.sec) + round(int(remaining.nanosec) / 1_000_000_000, 1),
            "recoveries": int(feedback.number_of_recoveries), "updated": round(time.time(), 3),
        }
        self.touch()

    def on_waypoint_feedback(self, message: object) -> None:
        previous = self.data.get("navigation", {})
        self.data["navigation"] = {
            **(previous if isinstance(previous, dict) else {}),
            "available": True, "state": "navigating", "label": "FOLLOWING WAYPOINTS",
            "action": "waypoints", "current_waypoint": int(message.feedback.current_waypoint),
            "updated": round(time.time(), 3),
        }
        self.touch()

    def on_command(self, message: Twist) -> None:
        now = time.time()
        previous = self.data.get("command", {})
        sequence = int(previous.get("sequence", 0)) + 1 if isinstance(previous, dict) else 1
        linear_x = float(message.linear.x)
        linear_y = float(message.linear.y)
        angular_z = float(message.angular.z)
        if getattr(self, "wiggle_started", None) is not None and (
            abs(linear_x - getattr(self, "wiggle_expected_linear", 0.0)) > 0.01 or abs(linear_y) > 0.001
            or abs(angular_z - self.wiggle_expected_angular) > 0.02
        ):
            # Another controller has taken over /cmd_vel; yield immediately.
            self.stop_angry_wiggle()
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
        text = re.sub(r"^\[\[[^\]]+\]\]", "", message.data.strip()).strip()
        now = time.time()
        # The TTS topic carries text rather than audio timing. This estimate
        # keeps the expression active for a natural reading duration.
        duration = min(max(len(text) * 0.095 + 1.5, 2.0), 60.0)
        previous = self.data.get("speech", {})
        state = str(previous.get("state", "idle")) if isinstance(previous, dict) else "idle"
        state_updated = float(previous.get("state_updated", 0)) if isinstance(previous, dict) else 0
        self.data["speech"] = {
            "available": True,
            "text": text,
            "speaking": state == "speaking" if state_updated else bool(text),
            "started": now,
            "speaking_until": now + duration,
            "state": state,
            "state_updated": state_updated,
        }
        self.add_event("TTS", text, "speech", now)
        cue = classify_activity(text, "speech")
        if cue:
            TelemetryNode.set_activity(self, *cue, now=now)
        self.touch()

    def on_explore_status(self, message: String) -> None:
        try:
            payload = json.loads(message.data)
        except (TypeError, ValueError, json.JSONDecodeError):
            self.get_logger().warning("Ignoring invalid /explore/status JSON")
            return
        if not isinstance(payload, dict):
            return
        previous = self.data.get("explore", {})
        sequence = int(previous.get("sequence", 0)) + 1 if isinstance(previous, dict) else 1
        self.data["explore"] = {
            **payload,
            "available": True,
            "fresh": True,
            "sequence": sequence,
            "received": round(time.time(), 3),
        }
        self.touch()

    def on_voice_state(self, message: String) -> None:
        state = message.data.strip().lower()
        if state not in {"idle", "listening", "processing", "speaking"}:
            return
        now = time.time()
        speech = self.data.get("speech", {})
        if not isinstance(speech, dict):
            speech = {}
        self.data["speech"] = {
            **speech,
            "available": True,
            "state": state,
            "state_updated": now,
            "speaking": state == "speaking",
        }
        if self.followup_armed_at:
            if time.monotonic() - self.followup_armed_at > 45.0:
                self.followup_context = ""
                self.followup_armed_at = 0.0
                self.followup_seen_speaking = False
            elif state == "speaking":
                self.followup_seen_speaking = True
            elif state == "idle" and self.followup_seen_speaking:
                self.dashboard_followup_pub.publish(String(data=self.followup_context))
                self.followup_context = ""
                self.followup_armed_at = 0.0
                self.followup_seen_speaking = False
        self.touch()
        # Voice cues drive visible animation, so persist them immediately.
        # Ordinary telemetry remains on the slower periodic cache timer.
        self.write_cache()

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

    def on_amcl_pose(self, message: PoseWithCovarianceStamped) -> None:
        """Record how sure AMCL is, not just where it thinks the robot is.

        The same limits the navigation localization gate enforces are
        reported here, so the dashboard shows exactly the condition that
        will refuse to drive.
        """
        covariance = list(message.pose.covariance)
        deviations = []
        for index in (0, 7, 35):
            value = covariance[index] if index < len(covariance) else float("nan")
            deviations.append(
                math.sqrt(value) if isinstance(value, (int, float))
                and math.isfinite(value) and value >= 0.0 else None
            )
        x_std, y_std, yaw_std = deviations
        if None in deviations:
            quality, reason = "lost", "AMCL reported an unusable covariance"
        else:
            position = max(x_std, y_std)
            if position > LOCALIZATION_POSITION_STD_LIMIT or yaw_std > LOCALIZATION_YAW_STD_LIMIT:
                quality, reason = "lost", "Pose spread is too wide to drive on"
            elif (position > LOCALIZATION_POSITION_STD_LIMIT * 0.6
                    or yaw_std > LOCALIZATION_YAW_STD_LIMIT * 0.6):
                quality, reason = "weak", "Pose is drifting; drive with care"
            else:
                quality, reason = "good", "Localized"
        self.data["localization"] = {
            "available": True,
            "quality": quality,
            "trusted": quality in ("good", "weak"),
            "x_std": round(x_std, 4) if x_std is not None else None,
            "y_std": round(y_std, 4) if y_std is not None else None,
            "yaw_std": round(yaw_std, 4) if yaw_std is not None else None,
            "updated": round(time.time(), 3),
            "reason": reason,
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

    def on_host_battery(self, message: Float32) -> None:
        vdd_in = round(float(message.data), 2)
        filtered_voltage = self.host_battery_estimator.update(vdd_in)
        if filtered_voltage is None:
            return
        self.data["host_battery"] = {
            "available": True,
            "voltage": vdd_in,  # VDD_IN voltage (5.0-5.2V range)
            "filtered_voltage": round(filtered_voltage, 3),
            "percent": battery_percent(filtered_voltage, VDD_IN_TO_BATTERY_HEALTH),
            "estimated": True,
            "calibration": "vdd_in-health-proxy",  # Uses VDD_IN as proxy for battery health
        }
        self.touch()

    def update_transform(self) -> None:
        try:
            transform: TransformStamped = self.tf_buffer.lookup_transform(
                "base_link", "arm5", rclpy.time.Time()
            )
        except TransformException:
            pass
        else:
            translation = transform.transform.translation
            rotation = transform.transform.rotation
            self.data["end_effector"] = {
                "available": True,
                "frame": "arm5",
                "position_m": [round(translation.x, 3), round(translation.y, 3), round(translation.z, 3)],
                "orientation_deg": quaternion_to_euler(rotation.x, rotation.y, rotation.z, rotation.w),
            }
            self.touch()
        try:
            transform = self.tf_buffer.lookup_transform("map", "base_link", rclpy.time.Time())
        except TransformException:
            self.data["map_pose"] = {"available": False}
        else:
            translation = transform.transform.translation
            rotation = transform.transform.rotation
            self.data["map_pose"] = {
                "available": True, "frame": "map",
                "x": round(float(translation.x), 3), "y": round(float(translation.y), 3),
                "yaw": round(math.radians(quaternion_to_euler(rotation.x, rotation.y, rotation.z, rotation.w)[2]), 5),
                "updated": round(time.time(), 3),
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
            if float(speech.get("state_updated", 0)):
                speech["speaking"] = speech.get("state") == "speaking"
            else:
                speech["speaking"] = time.time() < float(speech.get("speaking_until", 0))
        self.refresh_activity()
        self.refresh_navigation()
        now = time.time()
        tracking = dict(self.data.get("tracking", {}))
        tracking["fresh"] = bool(
            tracking.get("active") and tracking.get("received") and
            now - float(tracking.get("received", 0)) <= 1.5
        )
        tracking["available"] = bool(tracking.get("fresh") and TRACKING_IMAGE.is_file())
        self.data["tracking"] = tracking
        camera = dict(self.data.get("camera", {}))
        camera["fresh"] = bool(
            camera.get("received") and now - float(camera.get("received", 0)) <= 2.5
        )
        camera["available"] = bool(camera.get("fresh") and CAMERA_IMAGE.is_file())
        self.data["camera"] = camera
        explore = dict(self.data.get("explore", {}))
        explore["fresh"] = bool(
            explore.get("received") and now - float(explore.get("received", 0)) <= 10.0
        )
        explore["available"] = bool(explore.get("fresh"))
        self.data["explore"] = explore
        activity = self._display_activity(now)
        previous_display = self.data.get("display_activity", {})
        changed = bool(activity["active"]) != bool(previous_display.get("active")) or (
            activity["active"] and activity["kind"] != previous_display.get("kind"))
        self.data["display_activity"] = {
            **activity,
            "sequence": int(previous_display.get("sequence", 0)) + (1 if changed else 0),
            "started": now if changed and activity["active"] else previous_display.get("started", 0),
        }
        self.display_wake.update(bool(activity["active"]))
        self.data["collector_alive"] = time.time()
        try:
            descriptor, temporary = tempfile.mkstemp(prefix="m3-telemetry-", dir="/tmp")
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, separators=(",", ":"))
            os.replace(temporary, CACHE)
        except OSError as error:
            self.get_logger().warning(f"Could not write telemetry cache: {error}")

    def _display_activity(self, now: float) -> dict[str, object]:
        tracking = self.data.get("tracking", {})
        if isinstance(tracking, dict) and tracking.get("active"):
            return {"active": True, "kind": "tracking"}
        navigation = self.data.get("navigation", {})
        if isinstance(navigation, dict) and navigation.get("state") in {"navigating", "running", "active"}:
            return {"active": True, "kind": "navigation"}
        speech = self.data.get("speech", {})
        if isinstance(speech, dict) and (
                speech.get("state") in {"listening", "processing", "speaking"} or speech.get("speaking")):
            return {"active": True, "kind": "voice"}
        command = self.data.get("command", {})
        motion = self.data.get("motion", {})
        if ((isinstance(command, dict) and command.get("active")) or
                (isinstance(motion, dict) and (
                    abs(float(motion.get("linear_mps", 0))) > 0.02 or
                    abs(float(motion.get("angular_dps", 0))) > 2.0))):
            return {"active": True, "kind": "motion"}
        activity = self.data.get("activity", {})
        if isinstance(activity, dict) and activity.get("state") not in {None, "", "idle", "ready"}:
            return {"active": True, "kind": str(activity.get("state"))}
        events = self.data.get("events", {})
        values = events.get("values", []) if isinstance(events, dict) else []
        if values:
            latest = values[-1]
            if (latest.get("level") in {"error", "fatal"} and
                    now - float(latest.get("timestamp", 0)) <= 15):
                return {"active": True, "kind": "error"}
        return {"active": False, "kind": "idle"}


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

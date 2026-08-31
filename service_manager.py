#!/usr/bin/env python3
"""Independent process manager for the M3 Pro service dashboard.

The HTTP server binds to localhost only.  Commands are selected from the fixed
catalog below; no command text supplied by a browser is ever executed.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import signal
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Empty, Queue
from urllib.parse import unquote


ROOT = Path(__file__).resolve().parent
USER_HOME = Path.home()
ROBOT_WS = Path(os.environ.get("M3_ROBOT_WS", USER_HOME / "M3Pro_ws"))
MICROROS_WS = Path(os.environ.get("M3_MICROROS_WS", USER_HOME / "mircoROS_agent"))
JOY_CONTROL = Path(os.environ.get("M3_JOY_CONTROL", USER_HOME / "joy_control/start_joy_controller.py"))
MAP_PREFIX = Path(os.environ.get("M3_MAP_OUTPUT", USER_HOME / "map/latest"))
TELEMETRY_CACHE_FILE = Path(os.environ.get("M3_TELEMETRY_CACHE", "/tmp/m3-dashboard-telemetry.json"))
RESUME_CHECKPOINT_FILE = MAP_PREFIX.with_suffix(".resume.json")
ASR_LIB_DIR = Path(os.environ.get("M3_ASR_LIB_DIR", USER_HOME / "software/vioce_toolbox_lib"))
ROADNET = Path(os.environ.get("M3_ROADNET", ROBOT_WS / "RoadNetwork/cli/roadnet"))
STATE_DIR = Path(os.environ.get("M3_SERVICE_STATE", USER_HOME / ".local/state/m3pro/services"))
AUTOSTART_FILE = STATE_DIR / "autostart.json"
TOKEN_FILE = STATE_DIR / "service-token"
ONE_SHOT_BOOT_PROFILE_FILE = STATE_DIR / "one-shot-boot-profile.json"
MOTION_INHIBIT_FILE = STATE_DIR / "motion-inhibit"
RESUME_REQUEST_FILE = STATE_DIR / "explore-resume-request.json"
STANDBY_SNAPSHOT_FILE = STATE_DIR / "standby-snapshot.json"
STANDBY_CONFIG_FILE = STATE_DIR / "standby-config.json"
DEFAULT_STANDBY_IDLE_MINUTES = 15
MIN_STANDBY_IDLE_MINUTES = 1
MAX_STANDBY_IDLE_MINUTES = 180
ARM_SERIAL_DEVICE = Path(os.environ.get("M3_ARM_SERIAL_DEVICE", "/dev/myserial"))
ROS_ENV = Path(os.environ.get("M3_ROS_ENV", ROBOT_WS / "startup/ros-env.sh"))
WIFI_ADAPTERS = {
    "onboard": {"interface": "wlP1p1s0", "wifi": "wifihaar", "hotspot": "Hotspot", "label": "ONBOARD"},
    "usb": {"interface": "wlx001f05570672", "wifi": "wifihaar-mt7612u", "label": "USB"},
}
ROS_PREFIX = (
    f"source {ROS_ENV}; export ROS_DOMAIN_ID=${{ROS_DOMAIN_ID:-30}}; "
    "export MACHINE=${MACHINE:-OrinNano}; "
)
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def atomic_json_write(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def load_json_object(path: Path) -> dict[str, object] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return None


def get_standby_config() -> dict[str, object]:
    stored = load_json_object(STANDBY_CONFIG_FILE) or {}
    try:
        minutes = int(stored.get("idle_timeout_minutes", DEFAULT_STANDBY_IDLE_MINUTES))
    except (TypeError, ValueError):
        minutes = DEFAULT_STANDBY_IDLE_MINUTES
    minutes = max(MIN_STANDBY_IDLE_MINUTES, min(MAX_STANDBY_IDLE_MINUTES, minutes))
    return {"idle_timeout_minutes": minutes}


def set_standby_config(idle_timeout_minutes: object) -> dict[str, object]:
    try:
        minutes = int(idle_timeout_minutes)
    except (TypeError, ValueError) as error:
        raise ValueError("idle_timeout_minutes must be a number") from error
    minutes = max(MIN_STANDBY_IDLE_MINUTES, min(MAX_STANDBY_IDLE_MINUTES, minutes))
    atomic_json_write(STANDBY_CONFIG_FILE, {"idle_timeout_minutes": minutes})
    return {"idle_timeout_minutes": minutes}


def arm_torque_frame(enabled: bool) -> bytes:
    """Build the raw ARM_TORQUE serial frame the M3 Pro controller firmware
    expects, matching the vendor protocol in ~/config_robot.py
    (MicroROS_Robot.set_arm_torque): a fixed HEAD/DEVICE_ID/checksum framing
    around a single command byte. Reimplemented here, self-contained, so the
    dashboard does not depend on that external script. This is the only
    documented way to actually de-energize the arm servos: the "arm" ROS
    launch is merely a status/feedback publisher and has no effect on
    firmware-level torque state.
    """
    head, device_id, order = 0xFF, 0xFC, 0x22
    complement = 257 - device_id
    value = 1 if enabled else 0
    length = 1
    checksum = (head + device_id + (length + 0x03) + order + (complement + value)) % 256
    return bytes([head, device_id, length + 0x03, order, value, checksum])


def kiosk_definition() -> "ServiceDefinition":
    """The native QML dashboard is the sole supported kiosk."""
    return ServiceDefinition(
        "kiosk", "Kiosk Display", "system", "Fullscreen Qt/QML dashboard",
        f"exec {ROOT}/qml-kiosk.sh", "qmlscene .*/robot-dashboard/qml/Main.qml",
        detail={"display": "DP-1 · 1920×1080", "session": "Local X11 touchscreen", "frontend": "Qt/QML"},
    )


@dataclass(frozen=True)
class ServiceDefinition:
    id: str
    name: str
    group: str
    description: str
    command: str = ""
    process_pattern: str = ""
    nodes: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    motion_critical: bool = False
    detail: dict[str, str] = field(default_factory=dict)
    stop_command: str = ""
    children: tuple[str, ...] = ()
    health_file: str = ""
    health_max_age: int = 0


MAPPERS = ("gmapping", "cartographer", "slam_toolbox", "rtabmap", "explore")
LOCALIZERS = ("nav2", "cartographer_localization", "road_network")
REQUIRED_PACKAGES = {
    "camera": ("m3pro_bringup",), "lidar": ("m3pro_bringup",),
    "odometry": ("m3pro_bringup",), "model_tf": ("m3pro_bringup",),
    "apriltag": ("m3pro_bringup",), "arm": ("m3pro_bringup",),
    "mcp": ("m3pro_bringup",), "tracker": ("m3pro_bringup",),
    "pcl_segment": ("m3pro_bringup",), "waste_detect": ("m3pro_bringup",),
    "kinematics": ("m3pro_bringup",), "common_service": ("m3pro_bringup",),
    "asr": ("multi_brains_pre",), "openclaw_bridge": ("multi_brains_pre",),
    "gmapping": ("slam_gmapping",), "cartographer": ("slam_mapping", "cartographer_ros"),
    "slam_toolbox": ("slam_mapping",), "rtabmap": ("rtabmap_launch",),
    "nav2": ("M3Pro_navigation",), "cartographer_localization": ("M3Pro_navigation", "cartographer_ros"),
    "docking": ("M3Pro_navigation", "opennav_docking"),
    "explore": ("explore_frontier", "slam_mapping", "M3Pro_navigation"),
    "save_map": ("nav2_map_server",), "save_pose_graph": ("slam_mapping",),
    "remote_control": ("yahboomcar_ctrl",), "keyboard_control": ("yahboomcar_ctrl",),
}
REQUIRED_PATHS = {
    "controller": ("/dev/myserial", str(MICROROS_WS / "install/setup.bash")),
    "remote_control": (str(JOY_CONTROL),),
    "nav2": (str(MAP_PREFIX.with_suffix(".yaml")), str(MAP_PREFIX.with_suffix(".pgm"))),
    "asr": (str(ASR_LIB_DIR / "libasr_engine.so.1"),),
    "road_network": (str(ROADNET),),
}
HEALTH_TOPICS = {
    "controller": ("/battery", "/imu"),
    "camera": ("/camera/color/image_raw", "/camera/depth/image_raw"),
    "lidar": ("/scan",),
    "odometry": ("/odom", "/odom_raw"),
    "robot_model": ("/joint_states", "/tf"),
    "arm": ("/arm_status/arm_joint",),
    "openclaw_bridge": ("/tts",),
    "telemetry": ("/rosout",),
    "host_battery": ("/host_battery",),
    "gmapping": ("/map",), "cartographer": ("/map",), "slam_toolbox": ("/map",),
    "nav2": ("/plan", "/cmd_vel"), "road_network": ("/road_net_nav",),
    "explore": ("/explore/status", "/map", "/scan", "/explore/depth_obstacles", "/plan", "/cmd_vel"),
}


class TopicMonitor:
    """Expose topic publisher health cached by the native ROS graph monitor."""
    def __init__(self) -> None:
        pass

    def snapshot(self, service_id: str) -> list[dict[str, object]]:
        return GRAPH.topic_snapshot(service_id)


TOPICS = TopicMonitor()


class RosGraphMonitor:
    """Cache ROS graph discovery so UI polling never starts a ROS CLI process."""
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.nodes: set[str] = set()
        self.topics: dict[str, dict[str, object]] = {}
        self.mode = "starting"
        self.error = ""
        self.stopping = threading.Event()
        self.zero_motion_requests: Queue[threading.Event] = Queue()

    @staticmethod
    def _query() -> set[str]:
        try:
            result = subprocess.run(["bash", "-lc", ROS_PREFIX + "ros2 node list 2>/dev/null"], capture_output=True, text=True, timeout=8, check=False)
            return {line.strip() for line in result.stdout.splitlines() if line.strip()}
        except (OSError, subprocess.TimeoutExpired):
            return set()

    def _run(self) -> None:
        # rclpy graph discovery avoids repeatedly starting the comparatively
        # expensive ROS CLI. The CLI path is only a compatibility fallback.
        try:
            os.environ.setdefault("ROS_DOMAIN_ID", "30")
            import rclpy
            from geometry_msgs.msg import Twist
            rclpy.init(args=None)
            node = rclpy.create_node("m3_service_health_monitor")
            zero_motion_publisher = node.create_publisher(Twist, "/cmd_vel", 10)
            with self.lock: self.mode = "rclpy"
            try:
                next_graph_update = 0.0
                while not self.stopping.is_set():
                    rclpy.spin_once(node, timeout_sec=0.05)
                    requests = []
                    while True:
                        try:
                            requests.append(self.zero_motion_requests.get_nowait())
                        except Empty:
                            break
                    if requests:
                        for _ in range(20):
                            zero_motion_publisher.publish(Twist())
                            rclpy.spin_once(node, timeout_sec=0.05)
                        for request in requests:
                            request.set()
                    monotonic_now = time.monotonic()
                    if monotonic_now < next_graph_update:
                        continue
                    names = {f"{namespace.rstrip('/')}/{name}" if namespace != "/" else f"/{name}" for name, namespace in node.get_node_names_and_namespaces()}
                    now = time.time()
                    topics = {}
                    for topic in {value for values in HEALTH_TOPICS.values() for value in values}:
                        publishers = len(node.get_publishers_info_by_topic(topic))
                        topics[topic] = {"topic": topic, "publishers": publishers, "observed_at": now}
                    with self.lock:
                        self.nodes = names
                        self.topics = topics
                    next_graph_update = monotonic_now + 5.0
            finally:
                node.destroy_node()
                rclpy.shutdown()
            return
        except Exception as error:
            # Never fall back to ros2 CLI here: it starts a persistent daemon,
            # makes manager shutdown slow, and wastes CPU. Process/file health
            # remains available while the diagnostic explicitly reports this.
            with self.lock:
                self.mode = "unavailable"
                self.error = f"{type(error).__name__}: {error}"

    def start(self) -> None:
        threading.Thread(target=self._run, name="service-ros-graph-monitor", daemon=True).start()

    def publish_zero_motion(self, timeout: float = 3.0) -> bool:
        request = threading.Event()
        self.zero_motion_requests.put(request)
        return request.wait(timeout)

    def snapshot(self) -> set[str]:
        with self.lock: return set(self.nodes)

    def topic_snapshot(self, service_id: str) -> list[dict[str, object]]:
        now = time.time()
        with self.lock:
            return [
                {
                    **self.topics.get(topic, {"topic": topic, "publishers": 0, "observed_at": None}),
                    "age_seconds": round(now - self.topics[topic]["observed_at"], 1)
                    if topic in self.topics and self.topics[topic].get("observed_at") else None,
                }
                for topic in HEALTH_TOPICS.get(service_id, ())
            ]

    def diagnostic(self) -> dict[str, object]:
        with self.lock:
            return {"mode": self.mode, "error": self.error, "nodes": len(self.nodes), "topics": len(self.topics)}


GRAPH = RosGraphMonitor()


def service_catalog() -> dict[str, ServiceDefinition]:
    items = [
        ServiceDefinition("controller", "Controller Link", "core", "micro-ROS serial link to the M3 controller", f"source /opt/ros/humble/setup.bash; source {MICROROS_WS}/install/setup.bash; until [[ -r /dev/myserial && -w /dev/myserial ]]; do echo \"Waiting for /dev/myserial...\"; sleep 2; done; exec ros2 run micro_ros_agent micro_ros_agent serial --dev /dev/myserial -b 2000000 -v4", "micro_ros_agent.*--dev /dev/myserial", ("/YB_Node",), motion_critical=True, detail={"device": "/dev/myserial", "topics": "/battery · /imu · /cmd_vel"}),
        ServiceDefinition("base", "Camera & LiDAR", "core", "Orbbec camera and dual LiDAR fusion", dependencies=("controller",), motion_critical=True, detail={"camera": "Orbbec Dabai DCW2", "lidar": "Dual TOF LiDAR"}, children=("camera", "lidar")),
        ServiceDefinition("camera", "Orbbec Camera", "core_child", "RGB-D color, depth and camera calibration streams", ROS_PREFIX + "exec ros2 launch m3pro_bringup car_base.launch.py camera:=true lidar:=false odometry:=false model_tf:=false arm:=false apriltag:=false", "car_base.launch.py.*camera:=true lidar:=false", ("/camera/camera",), ("controller",), detail={"device": "Orbbec Dabai DCW2", "topics": "/camera/color/image_raw · /camera/depth/image_raw"}),
        ServiceDefinition("lidar", "Dual LiDAR", "core_child", "Front/rear TOF LiDAR drivers, merge and filtering", ROS_PREFIX + "exec ros2 launch m3pro_bringup car_base.launch.py camera:=false lidar:=true odometry:=false model_tf:=false arm:=false apriltag:=false", "car_base.launch.py.*camera:=false lidar:=true", ("/laserscan_multi_merger", "/laser_filter_node"), ("controller",), motion_critical=True, detail={"sensor": "Dual TOF LiDAR", "topics": "/scan · /scan_multi"}),
        ServiceDefinition("odometry", "Odometry", "core", "EKF state estimation and filtered odometry", ROS_PREFIX + "exec ros2 launch m3pro_bringup car_base.launch.py camera:=false lidar:=false odometry:=true model_tf:=false arm:=false apriltag:=false", "car_base.launch.py($| camera:=false lidar:=false odometry:=true)", ("/ekf_filter_node",), ("controller",), (), True, {"topics": "/odom · /imu", "frames": "odom → base_footprint"}),
        ServiceDefinition("robot_model", "Robot Model & TF", "core", "URDF, joint states, fixed transforms and AprilTag", dependencies=("controller",), detail={"model": "M3 Pro URDF"}, children=("model_tf", "apriltag")),
        ServiceDefinition("model_tf", "Model & Static TF", "core_child", "URDF robot state, joint states and fixed transforms", ROS_PREFIX + "exec ros2 launch m3pro_bringup car_base.launch.py camera:=false lidar:=false odometry:=false model_tf:=true arm:=false apriltag:=false", "car_base.launch.py.*model_tf:=true.*apriltag:=false", ("/robot_state_publisher", "/joint_state_publisher"), ("controller",), detail={"topics": "/joint_states · /tf · /tf_static"}),
        ServiceDefinition("apriltag", "AprilTag", "core_child", "AprilTag camera detection", ROS_PREFIX + "exec ros2 launch m3pro_bringup car_base.launch.py camera:=false lidar:=false odometry:=false model_tf:=false arm:=false apriltag:=true", "car_base.launch.py.*model_tf:=false.*apriltag:=true", dependencies=("camera", "model_tf"), detail={"input": "/camera/color/image_raw"}),
        ServiceDefinition("arm", "Arm", "core", "Arm status and joint feedback", ROS_PREFIX + "exec ros2 launch m3pro_bringup car_base.launch.py camera:=false lidar:=false odometry:=false model_tf:=false arm:=true apriltag:=false", "car_base.launch.py($| camera:=false lidar:=false odometry:=false model_tf:=false arm:=true)", ("/arm_status",), ("controller",), motion_critical=True, detail={"topics": "/arm_status/arm_joint", "joints": "J1–J6"}),
        ServiceDefinition("remote_control", "Remote Controller", "manual", "USB gamepad controller for chassis, arm and gripper", f"exec /usr/bin/bash {ROOT}/manual-control-terminal.sh remote", r"start_joy_controller\.py|yahboom_joy_M3Pro", ("/joy_node", "/joy_ctrl"), ("controller",), ("keyboard_control", "nav2", "cartographer_localization", "road_network"), True, {"interface": "Native controller window", "input": "USB gamepad", "safety": "Stops motion when closed"}),
        ServiceDefinition("keyboard_control", "Keyboard Control", "manual", "Interactive keyboard teleoperation in a dedicated terminal", f"exec /usr/bin/bash {ROOT}/manual-control-terminal.sh keyboard", r"yahboom_keyboard(?:\s|$)", ("/yahboom_keyboard_ctrl",), ("controller",), ("remote_control", "nav2", "cartographer_localization", "road_network"), True, {"interface": "Interactive terminal", "keys": "I/J/K/L · Space stops", "safety": "Stops motion when closed"}),
        # MCP can be launched through m3pro_bringup or by the installed
        # multi_brains_pre entry point.  The latter is the robot's normal API
        # process and does not guarantee a discoverable ROS node, so its
        # long-lived process is the reliable health signal.
        ServiceDefinition("mcp", "MCP Robot API", "intelligence", "Robot tool and command interface", ROS_PREFIX + "exec ros2 launch m3pro_bringup mcp_service.launch.py mcp:=true arm_util:=false waste:=false", r"mcp_service\.launch\.py($| mcp:=true arm_util:=false)|multi_brains_pre(?:\.mcp_service|/lib/multi_brains_pre/mcp_service)", (), ("base",), motion_critical=True, detail={"implementation": "m3pro launch or multi_brains API"}),
        ServiceDefinition("vision", "Vision Services", "intelligence", "Object tracking, point clouds and waste recognition", dependencies=("base",), children=("tracker", "pcl_segment", "waste_detect")),
        ServiceDefinition("tracker", "Object Tracker", "intelligence_child", "Camera object tracking service", ROS_PREFIX + "exec ros2 launch m3pro_bringup arm_util.launch.py tracker:=true pcl:=false kinematics:=false common:=false display_windows:=false display_windows_only_track:=false", "arm_util.launch.py.*tracker:=true.*pcl:=false", ("/super_tracker",), ("base",)),
        ServiceDefinition("pcl_segment", "Point Cloud Segmentation", "intelligence_child", "Depth point-cloud segmentation service", ROS_PREFIX + "exec ros2 launch m3pro_bringup arm_util.launch.py tracker:=false pcl:=true kinematics:=false common:=false", "arm_util.launch.py.*tracker:=false.*pcl:=true", ("/pcl_segment",), ("base",)),
        ServiceDefinition("waste_detect", "Waste Detection", "intelligence_child", "Waste object recognition service", ROS_PREFIX + "exec ros2 launch m3pro_bringup mcp_service.launch.py mcp:=false arm_util:=false waste:=true tracker:=false pcl:=false kinematics:=false common:=false", "mcp_service.launch.py.*mcp:=false.*waste:=true", ("/waste_detect",), ("base",)),
        ServiceDefinition("arm_intelligence", "Arm Intelligence", "intelligence", "Inverse/forward kinematics and common services", dependencies=("arm",), motion_critical=True, children=("kinematics", "common_service")),
        ServiceDefinition("kinematics", "Arm Kinematics", "intelligence_child", "Inverse and forward arm kinematics", ROS_PREFIX + "exec ros2 launch m3pro_bringup arm_util.launch.py tracker:=false pcl:=false kinematics:=true common:=false", "arm_util.launch.py.*kinematics:=true.*common:=false", ("/kin_ik_fk",), ("arm",), motion_critical=True),
        ServiceDefinition("common_service", "Common Arm Service", "intelligence_child", "Shared arm intelligence services", ROS_PREFIX + "exec ros2 launch m3pro_bringup arm_util.launch.py tracker:=false pcl:=false kinematics:=false common:=true", "arm_util.launch.py.*kinematics:=false.*common:=true", ("/common_service",), ("arm",), motion_critical=True),
        ServiceDefinition("asr", "Speech Recognition", "intelligence", "USB microphone speech recognition", ROS_PREFIX + f"export LD_LIBRARY_PATH={ASR_LIB_DIR}${{LD_LIBRARY_PATH:+:${{LD_LIBRARY_PATH}}}}; exec ros2 run multi_brains_pre asr_detect --ros-args --params-file {ROBOT_WS}/install/m3pro_bringup/share/m3pro_bringup/config/common.yaml", "ros2 run multi_brains_pre asr_detect", ("/asr_detect",), detail={"audio": "USB C-Media input", "node": "/asr_detect"}),
        ServiceDefinition("openclaw_gateway", "OpenClaw Gateway", "intelligence", "OpenClaw user gateway", "systemctl --user start openclaw-gateway.service; exec sleep infinity", "openclaw-gateway|openclaw gateway", detail={"unit": "openclaw-gateway.service"}, stop_command="systemctl --user stop openclaw-gateway.service"),
        ServiceDefinition("openclaw_bridge", "OpenClaw Bridge", "intelligence", "ROS commands, replies and TTS bridge", ROS_PREFIX + f"exec ros2 run multi_brains_pre openclaw_bridge --ros-args --params-file {ROBOT_WS}/install/m3pro_bringup/share/m3pro_bringup/config/common.yaml", "ros2 run multi_brains_pre openclaw_bridge", ("/openclaw_bridge",), ("openclaw_gateway", "mcp"), detail={"topics": "/tts", "node": "/openclaw_bridge"}),
        ServiceDefinition("telemetry", "Telemetry Collector", "system", "ROS and Jetson telemetry persisted to SQLite", ROS_PREFIX + f"exec /usr/bin/python3 {ROOT}/telemetry.py", "python3 .*/robot-dashboard/telemetry.py", ("/m3_dashboard_telemetry",), detail={"storage": "SQLite", "database": str(ROOT / "data/telemetry.sqlite3")}, health_file="/tmp/m3-dashboard-telemetry.json", health_max_age=15),
        ServiceDefinition("host_battery", "Host Battery Monitor", "system", "Jetson VDD_IN rail voltage as a host battery health proxy", ROS_PREFIX + f"exec /usr/bin/python3 {ROOT}/host_battery_publisher.py", "python3 .*/robot-dashboard/host_battery_publisher.py", ("/host_battery_publisher",), detail={"sensor": "INA3221 VDD_IN", "topic": "/host_battery"}),
        ServiceDefinition("dashboard_api", "Dashboard API", "system", "Local dashboard web and telemetry API", f"exec /usr/bin/python3 {ROOT}/server.py", "python3 .*/robot-dashboard/server.py", detail={"endpoint": "127.0.0.1:8765"}),
        kiosk_definition(),
        ServiceDefinition("audio", "Audio Routing", "system", "USB C-Media microphone and speaker defaults", "pactl set-default-sink alsa_output.usb-C-Media_Electronics_Inc._USB_Audio_Device-00.analog-stereo || true; pactl set-default-source alsa_input.usb-C-Media_Electronics_Inc._USB_Audio_Device-00.mono-fallback || true; exec sleep infinity", "m3pro-audio-routing", detail={"input": "USB C-Media microphone", "output": "USB C-Media speaker"}),
        ServiceDefinition("gmapping", "GMapping", "mapping", "2D particle-filter mapping", ROS_PREFIX + "exec ros2 launch slam_gmapping slam_gmapping.launch.py", "ros2 launch slam_gmapping slam_gmapping.launch.py", ("/slam_gmapping",), ("controller", "base", "odometry"), tuple(x for x in MAPPERS + LOCALIZERS if x != "gmapping"), True, {"output": "raster map"}),
        ServiceDefinition("cartographer", "Cartographer", "mapping", "2D graph-based mapping", ROS_PREFIX + "exec ros2 launch slam_mapping cartographer.launch.py", "ros2 launch slam_mapping cartographer.launch.py", ("/cartographer_node",), ("controller", "base", "odometry"), tuple(x for x in MAPPERS + LOCALIZERS if x != "cartographer"), True, {"output": "raster map · pbstream"}),
        ServiceDefinition("slam_toolbox", "Slam Toolbox", "mapping", "Online asynchronous 2D mapping", ROS_PREFIX + "exec ros2 launch slam_mapping online_async_launch.py", "ros2 launch slam_mapping online_async_launch.py", ("/slam_toolbox",), ("controller", "base", "odometry"), tuple(x for x in MAPPERS + LOCALIZERS if x != "slam_toolbox"), True, {"output": "raster map · pose graph"}),
        ServiceDefinition("rtabmap", "RTAB-Map", "mapping", "RGB-D mapping and localization", ROS_PREFIX + "exec ros2 launch rtabmap_launch rtabmap.launch.py rgb_topic:=/camera/color/image_raw depth_topic:=/camera/depth/image_raw camera_info_topic:=/camera/color/camera_info odom_topic:=/odom", "ros2 launch rtabmap_launch rtabmap.launch.py", (), ("controller", "base", "odometry"), tuple(x for x in MAPPERS + LOCALIZERS if x != "rtabmap"), True, {"output": "~/.ros/rtabmap.db"}),
        ServiceDefinition("explore", "Autonomous Explore", "mapping", "Drives the house autonomously to build a full map, avoiding obstacles with lidar + depth camera", ROS_PREFIX + "exec ros2 launch explore_frontier explore.launch.py", "ros2 launch explore_frontier explore.launch.py", ("/frontier_explorer", "/explore_directional_safety_gate", "/bt_navigator", "/controller_server", "/collision_monitor", "/slam_toolbox"), ("controller", "base", "odometry", "model_tf"), tuple(x for x in MAPPERS + LOCALIZERS if x != "explore"), True, {"mapper": "Slam Toolbox", "planning": "Nav2 validated frontier staging goals", "obstacle avoidance": "directional front guard · collision monitor · lidar (/scan) + depth camera (/camera/depth/points)", "stops when": "no reachable frontiers remain", "output": f"{MAP_PREFIX}.yaml · latest.pgm (auto-saved on completion)"}),
        ServiceDefinition("nav2", "Navigation", "mode", "Nav2 targets and ordered waypoints with AMCL on the latest saved map", ROS_PREFIX + f"exec ros2 launch M3Pro_navigation house_navigation.launch.py map:={MAP_PREFIX}.yaml use_composition:=False", rf"ros2 launch M3Pro_navigation house_navigation.launch.py.*map:={re.escape(str(MAP_PREFIX))}\.yaml.*use_composition:=False", ("/bt_navigator", "/controller_server", "/waypoint_follower", "/amcl", "/map_server", "/localization_gate"), ("controller", "base", "odometry", "model_tf"), tuple(MAPPERS + ("cartographer_localization", "road_network", "remote_control", "keyboard_control")), True, {"localization": "AMCL", "map": f"{MAP_PREFIX}.yaml", "targets": "Single goal · ordered waypoint route", "process model": "Separate lifecycle nodes", "safety": "Localization gate holds the wheels when AMCL is unsure · stops manual control and mapping before launch"}),
        ServiceDefinition("cartographer_localization", "Rapid Relocalization", "mode", "Cartographer pbstream localization", ROS_PREFIX + "exec ros2 launch M3Pro_navigation cartographer_localization.launch.py", "ros2 launch M3Pro_navigation cartographer_localization.launch.py", ("/cartographer_node",), ("controller", "base", "odometry"), tuple(MAPPERS + ("nav2", "road_network", "remote_control", "keyboard_control")), True, {"map": "pbstream"}),
        ServiceDefinition("docking", "Charging Dock", "mode", "AprilTag-guided return to the charging dock", ROS_PREFIX + "exec ros2 launch M3Pro_navigation docking.launch.py", "ros2 launch M3Pro_navigation docking.launch.py", ("/docking_server", "/dock_pose_publisher"), ("controller", "base", "odometry", "model_tf", "camera", "apriltag", "nav2"), (), True, {"server": "Nav2 opennav_docking", "detection": "AprilTag 36h11 on the dock", "approach": "Visual servoing on the tag", "dock pose": "Dashboard dock marker"}, ROS_PREFIX + "exec ros2 service call /control_detection apriltag_localization/srv/ControlDetection \"{command: 2}\""),
        ServiceDefinition("road_network", "Road Network", "mode", "Docker road-network navigation stack", f"{ROADNET} start; exec sleep infinity", "docker.*roadnet|roadnet_nav2.launch.py", (), ("controller", "base", "odometry"), tuple(MAPPERS + ("nav2", "cartographer_localization", "remote_control", "keyboard_control")), True, {"container": "roadnet", "map": "map.yaml · map.geojson"}, f"{ROADNET} off"),
        ServiceDefinition("save_map", "Save Navigation Map", "mapping_action", "Save the live occupancy grid as latest.yaml and latest.pgm", ROS_PREFIX + f"mkdir -p {MAP_PREFIX.parent}; exec ros2 run nav2_map_server map_saver_cli -f {MAP_PREFIX} --free 0.196 --occ 0.65", rf"map_saver_cli.*-f {re.escape(str(MAP_PREFIX))}", detail={"output": f"{MAP_PREFIX}.yaml · latest.pgm", "compatible": "Any active mapper"}),
        ServiceDefinition("save_pose_graph", "Save Slam Toolbox Graph", "mapping_action", "Serialize the active Slam Toolbox pose graph", ROS_PREFIX + f"mkdir -p {MAP_PREFIX.parent}; exec ros2 service call /slam_toolbox/serialize_map slam_toolbox/srv/SerializePoseGraph \"{{filename: '{MAP_PREFIX}'}}\"", "ros2 service call /slam_toolbox/serialize_map", detail={"output": f"{MAP_PREFIX}.posegraph", "compatible": "Slam Toolbox only"}),
        ServiceDefinition("save_pbstream", "Save Cartographer PBStream", "mapping_action", "Write the active Cartographer state", ROS_PREFIX + f"mkdir -p {MAP_PREFIX.parent}; exec ros2 service call /write_state cartographer_ros_msgs/srv/WriteState \"{{filename: '{MAP_PREFIX}.pbstream'}}\"", "ros2 service call /write_state", detail={"output": f"{MAP_PREFIX}.pbstream", "compatible": "Cartographer only"}),
    ]
    return {item.id: item for item in items}


CATALOG = service_catalog()
STANDARD_PROFILE = ("controller", "base", "odometry", "robot_model", "arm", "mcp", "vision", "arm_intelligence", "asr", "openclaw_gateway", "openclaw_bridge", "audio", "telemetry", "host_battery", "dashboard_api")
PRIMARY_SERVICES = STANDARD_PROFILE + ("kiosk",)
MINIMAL_ONCE_PROFILE = ("controller", "telemetry", "dashboard_api", "kiosk")

# Standby keeps only the services needed to detect a wake trigger (touch or
# voice) and to speak/show the wake reaction. Everything else that can move
# the chassis, arm, or sensors (base/camera/lidar, odometry, robot model,
# arm, mcp, vision, arm intelligence, mapping/navigation/manual control) is
# fully stopped rather than merely inhibited, per the deliberate "deep"
# standby design: it saves the most power and CPU at the cost of a few
# seconds of relaunch time on wake.
STANDBY_KEEP_ALIVE = frozenset({
    "controller", "asr", "openclaw_gateway", "openclaw_bridge", "audio",
    "telemetry", "host_battery", "dashboard_api", "kiosk",
})
# A robot actively navigating, exploring, or under manual control is
# considered "busy": the idle-timeout monitor must never yank the wheels,
# lidar or nav stack out from under an in-progress task. The manual Standby
# button is exempt from this check by design - it always cancels the active
# task first (see ServiceManager.enter_standby).
STANDBY_BUSY_GROUPS = frozenset({"mapping", "mode", "manual"})


def _default_standby_restore_order() -> tuple[str, ...]:
    """Leaf services eligible for standby stop/restore, in a dependency-safe
    order derived from their declaration order in the catalog above (parents
    and their dependencies are always declared before the services that
    depend on them)."""
    excluded_groups = {"system", "mapping_action"}
    return tuple(
        service_id for service_id, definition in CATALOG.items()
        if service_id not in STANDBY_KEEP_ALIVE
        and not definition.children
        and definition.group not in excluded_groups
    )


STANDBY_RESTORE_ORDER = _default_standby_restore_order()


def service_token() -> str:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if len(token) >= 32:
            TOKEN_FILE.chmod(0o600)
            return token
    except OSError:
        pass
    token = secrets.token_hex(32)
    TOKEN_FILE.write_text(token + "\n", encoding="utf-8")
    TOKEN_FILE.chmod(0o600)
    return token


SERVICE_TOKEN = service_token()


class ServiceManager:
    def __init__(self, state_dir: Path = STATE_DIR) -> None:
        self.state_dir = state_dir
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.started_at: dict[str, float] = {}
        self.processes: dict[str, subprocess.Popen[str]] = {}
        self.failures: dict[str, int] = {}
        self.autostart = self._load_autostart()
        self._crash_restarts: dict[str, int] = {}
        self._clock_wall = time.time()
        self._clock_monotonic = time.monotonic()

    def clear_stale_explore_inhibit(self) -> bool:
        try:
            reason = MOTION_INHIBIT_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            return False
        if reason != "explore":
            return False
        if self._external_pid(CATALOG["explore"].process_pattern) is not None:
            return False
        MOTION_INHIBIT_FILE.unlink(missing_ok=True)
        return True

    # Autostart only launches each service once at manager startup (see
    # main()). A service that crashes afterwards - e.g. asr_detect/
    # openclaw_bridge dying on a transient ALSA/PortAudio error while
    # PulseAudio settles at boot - stays dead until someone opens the
    # dashboard and restarts it by hand. Watch autostart services and
    # respawn ones that land in the "failed" state, with a capped retry
    # count so a persistently broken service doesn't crash-loop forever.
    # Motion-critical services are deliberately excluded: an unattended
    # respawn of an arm/base control node is a safety decision, not a
    # convenience one, and should stay a manual action from the dashboard.
    _WATCHDOG_INTERVAL_SECONDS = 10
    _WATCHDOG_MAX_RESTARTS = 5
    _CLOCK_JUMP_SECONDS = 2.0

    @staticmethod
    def _clock_jump(previous_wall: float, previous_monotonic: float, wall: float, monotonic: float) -> float:
        return abs((wall - previous_wall) - (monotonic - previous_monotonic))

    def _recover_controller_clock(self, jump_seconds: float) -> None:
        try:
            state = self.status("controller", set())["state"]
        except Exception:
            return
        if state not in ("running", "external", "degraded"):
            return
        print(f"Host clock changed by {jump_seconds:.1f}s; safely reconnecting micro-ROS time sync.", flush=True)
        try:
            self.stop("controller")
            self.start("controller")
        except RuntimeError as error:
            print(f"Could not reconnect controller after clock change: {error}", flush=True)

    def _watchdog_loop(self) -> None:
        while True:
            time.sleep(self._WATCHDOG_INTERVAL_SECONDS)
            wall = time.time()
            monotonic = time.monotonic()
            jump_seconds = self._clock_jump(self._clock_wall, self._clock_monotonic, wall, monotonic)
            self._clock_wall = wall
            self._clock_monotonic = monotonic
            if jump_seconds >= self._CLOCK_JUMP_SECONDS:
                self._recover_controller_clock(jump_seconds)
            with self.lock:
                candidates = list(self.autostart)
            for service_id in candidates:
                definition = CATALOG.get(service_id)
                if definition is None or definition.motion_critical or definition.children:
                    continue
                try:
                    state = self.status(service_id, set())["state"]
                except Exception:
                    continue
                if state != "failed":
                    self._crash_restarts.pop(service_id, None)
                    continue
                attempts = self._crash_restarts.get(service_id, 0)
                if attempts >= self._WATCHDOG_MAX_RESTARTS:
                    continue
                self._crash_restarts[service_id] = attempts + 1
                try:
                    self.start(service_id)
                except RuntimeError:
                    pass

    @staticmethod
    def network_modes() -> dict[str, object]:
        """Report the two fixed Wi-Fi adapters without touching their state."""
        states = {adapter: {"adapter": adapter, **details, "mode": "offline", "connection": "", "active": False} for adapter, details in WIFI_ADAPTERS.items()}
        try:
            result = subprocess.run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", "status"], capture_output=True, text=True, timeout=4, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return {"adapters": list(states.values()), "available": False}
        by_interface = {details["interface"]: adapter for adapter, details in WIFI_ADAPTERS.items()}
        for line in result.stdout.splitlines():
            fields = line.split(":", 3)
            if len(fields) != 4 or fields[1] != "wifi" or fields[0] not in by_interface:
                continue
            adapter = by_interface[fields[0]]
            state, connection = fields[2], fields[3]
            details = WIFI_ADAPTERS[adapter]
            mode = "hotspot" if connection == details.get("hotspot") else "wifi" if state == "connected" else "offline"
            states[adapter].update({"mode": mode, "connection": connection, "active": state == "connected"})
        return {"adapters": list(states.values()), "available": True}

    def set_network_mode(self, adapter: str, mode: str) -> dict[str, object]:
        """Activate one approved profile on one approved Wi-Fi adapter."""
        if adapter not in WIFI_ADAPTERS:
            raise ValueError("Unknown Wi-Fi adapter")
        if mode not in ("wifi", "hotspot"):
            raise ValueError("Network mode must be 'wifi' or 'hotspot'")
        details = WIFI_ADAPTERS[adapter]
        if mode not in details:
            raise ValueError(f"{details['label'].title()} Wi-Fi supports Wi-Fi mode only")
        profile = details[mode]
        with self.lock:
            try:
                result = subprocess.run(["nmcli", "connection", "up", profile, "ifname", details["interface"]], capture_output=True, text=True, timeout=25, check=False)
            except subprocess.TimeoutExpired:
                raise RuntimeError("Network switch timed out")
            except OSError as error:
                raise RuntimeError(f"NetworkManager unavailable: {error}")
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout or "NetworkManager rejected the request").strip())
        return self.network_modes()

    def _load_autostart(self) -> set[str]:
        try:
            values = json.loads((self.state_dir / "autostart.json").read_text(encoding="utf-8"))
            return {value for value in values if value in CATALOG}
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            return set()

    def _save_autostart(self) -> None:
        target = self.state_dir / "autostart.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(sorted(self.autostart), indent=2) + "\n", encoding="utf-8")

    def _load_one_shot_boot_profile(self) -> tuple[str, ...] | None:
        try:
            value = json.loads(ONE_SHOT_BOOT_PROFILE_FILE.read_text(encoding="utf-8"))
            profile = str(value.get("profile", ""))
            if profile == "minimal_once":
                return MINIMAL_ONCE_PROFILE
            return None
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            return None

    def _clear_one_shot_boot_profile(self) -> None:
        ONE_SHOT_BOOT_PROFILE_FILE.unlink(missing_ok=True)

    def arm_one_shot_minimal_boot(self) -> dict[str, object]:
        ONE_SHOT_BOOT_PROFILE_FILE.parent.mkdir(parents=True, exist_ok=True)
        ONE_SHOT_BOOT_PROFILE_FILE.write_text(json.dumps({"profile": "minimal_once"}) + "\n", encoding="utf-8")
        return {"profile": "minimal_once", "services": list(MINIMAL_ONCE_PROFILE)}

    def _pidfile(self, service_id: str) -> Path:
        return self.state_dir / f"{service_id}.pid"

    def _logfile(self, service_id: str) -> Path:
        return self.state_dir / f"{service_id}.log"

    @staticmethod
    @lru_cache(maxsize=None)
    def package_available(package: str) -> bool:
        try:
            from ament_index_python.packages import get_package_prefix
            get_package_prefix(package)
            return True
        except Exception:
            return False

    @staticmethod
    def missing_requirements(service_id: str) -> list[str]:
        missing = [path for path in REQUIRED_PATHS.get(service_id, ()) if not Path(path).exists()]
        for package in REQUIRED_PACKAGES.get(service_id, ()):
            if not ServiceManager.package_available(package): missing.append(f"ROS package {package}")
        return missing

    def _owned_pid(self, service_id: str) -> int | None:
        process = self.processes.get(service_id)
        if process is not None and process.poll() is not None:
            self.processes.pop(service_id, None)
            self._pidfile(service_id).unlink(missing_ok=True)
            self.started_at.pop(service_id, None)
            if process.returncode:
                self.failures[service_id] = int(process.returncode)
            return None
        try:
            pid = int(self._pidfile(service_id).read_text().strip())
            os.kill(pid, 0)
            return pid
        except (OSError, ValueError):
            self._pidfile(service_id).unlink(missing_ok=True)
            return None

    @staticmethod
    def _external_pid(pattern: str) -> int | None:
        return ServiceManager._external_pid_from_snapshot(pattern, ServiceManager.process_snapshot())

    @staticmethod
    def process_snapshot() -> list[tuple[int, str]]:
        """Read the process table once for a complete dashboard snapshot."""
        try:
            result = subprocess.run(["ps", "-eo", "pid=,args="], capture_output=True, text=True, timeout=1, check=False)
            rows = []
            for line in result.stdout.splitlines():
                parts = line.strip().split(maxsplit=1)
                if len(parts) == 2 and parts[0].isdigit(): rows.append((int(parts[0]), parts[1]))
            return rows
        except (OSError, subprocess.TimeoutExpired):
            return []

    @staticmethod
    def _external_pid_from_snapshot(pattern: str, processes: list[tuple[int, str]]) -> int | None:
        try:
            matches = [(pid, command) for pid, command in processes if pid != os.getpid() and re.search(pattern, command)]
            # Startup wrappers often repeat their child's command text. Prefer
            # the actual worker process, which gives the UI and stop wait loop
            # the meaningful PID instead of the transient shell wrapper.
            return next((pid for pid, command in matches if not re.match(r"(?:/(?:usr/)?bin/)?(?:ba)?sh\b", command)), matches[0][0] if matches else None)
        except re.error:
            return None

    @staticmethod
    def ros_nodes() -> set[str]:
        return GRAPH.snapshot()

    def status(self, service_id: str, nodes: set[str] | None = None, processes: list[tuple[int, str]] | None = None) -> dict[str, object]:
        definition = CATALOG[service_id]
        public_definition = asdict(definition)
        for private_field in ("command", "process_pattern", "stop_command", "health_file", "health_max_age"):
            public_definition.pop(private_field, None)
        nodes = nodes if nodes is not None else self.ros_nodes()
        if definition.children:
            child_states = [self.status(child_id, nodes, processes) for child_id in definition.children]
            rank = {"failed": 6, "unavailable": 5, "degraded": 4, "starting": 3, "external": 2, "running": 2, "stopped": 1}
            state = max((child["state"] for child in child_states), key=lambda value: rank.get(value, 0))
            if all(child["state"] == "stopped" for child in child_states): state = "stopped"
            elif all(child["state"] in ("running", "external") for child in child_states): state = "running"
            elif state in ("running", "external", "stopped"): state = "degraded"
            diagnosis = " · ".join(f'{child["name"]}: {child["state"]}' for child in child_states)
            return {
                **public_definition, "state": state, "diagnosis": diagnosis, "pid": None,
                "available": all(child.get("available", True) for child in child_states),
                "missing_requirements": [item for child in child_states for item in child.get("missing_requirements", [])],
                "owned": any(child["owned"] for child in child_states), "autostart": service_id in self.autostart,
                "present_nodes": [node for child in child_states for node in child["present_nodes"]],
                "missing_nodes": [node for child in child_states for node in child["missing_nodes"]],
                "started_at": None, "uptime_seconds": None, "topic_health": [],
                "log": " · ".join(child["log"] for child in child_states),
            }
        pid = self._owned_pid(service_id)
        external_pid = None if pid or not definition.process_pattern else (
            self._external_pid_from_snapshot(definition.process_pattern, processes)
            if processes is not None else self._external_pid(definition.process_pattern)
        )
        present_nodes = [node for node in definition.nodes if node in nodes]
        missing_nodes = [node for node in definition.nodes if node not in nodes]
        if definition.health_file:
            try: file_healthy = time.time() - Path(definition.health_file).stat().st_mtime <= definition.health_max_age
            except OSError: file_healthy = False
            if file_healthy:
                present_nodes = list(definition.nodes)
                missing_nodes = []
        # A ROS graph entry can remain visible briefly after a crash. Require a
        # real process as the ownership signal, then use nodes/files/topics to
        # decide whether that process is healthy.
        running = bool(pid or external_pid)
        missing_requirements = self.missing_requirements(service_id)
        if not running:
            if missing_requirements:
                state = "unavailable"
                diagnosis = "Unavailable: " + ", ".join(missing_requirements)
            elif service_id in self.failures:
                state = "failed"
                diagnosis = f"Process exited with code {self.failures[service_id]}"
            else:
                state = "stopped"
                diagnosis = "Service is not running"
        elif pid and time.time() - self.started_at.get(service_id, 0) < 8 and missing_nodes:
            state = "starting"
            diagnosis = "Waiting for required ROS nodes"
        elif missing_nodes:
            state = "degraded"
            diagnosis = "Missing: " + ", ".join(missing_nodes)
        elif external_pid and not pid:
            state = "external"
            diagnosis = "Running outside the service manager"
        else:
            state = "running"
            diagnosis = "All configured health checks pass"
        result = {
            **public_definition, "state": state, "diagnosis": diagnosis,
            "available": not missing_requirements, "missing_requirements": missing_requirements,
            "pid": pid or external_pid, "owned": bool(pid), "autostart": service_id in self.autostart,
            "present_nodes": present_nodes, "missing_nodes": missing_nodes,
            "started_at": int(self.started_at.get(service_id, 0)) or None,
            "uptime_seconds": round(time.time() - self.started_at[service_id]) if service_id in self.started_at and pid else None,
            "topic_health": TOPICS.snapshot(service_id),
            "log": str(self._logfile(service_id)),
        }
        if service_id == "explore":
            result["resume"] = self.explore_resume_info()
        return result

    def explore_resume_info(self) -> dict[str, object]:
        graph_paths = (MAP_PREFIX.with_suffix(".posegraph"), MAP_PREFIX.with_suffix(".data"))
        map_paths = (MAP_PREFIX.with_suffix(".yaml"), MAP_PREFIX.with_suffix(".pgm"))
        graph_available = all(path.is_file() and path.stat().st_size > 0 for path in graph_paths)
        map_available = all(path.is_file() and path.stat().st_size > 0 for path in map_paths)
        checkpoint = load_json_object(RESUME_CHECKPOINT_FILE)
        available = False
        reason = "No saved pose graph"
        pose = None
        if checkpoint is not None and graph_available and map_available:
            candidate = checkpoint.get("pose")
            if isinstance(candidate, dict) and all(key in candidate for key in ("x", "y", "yaw")):
                pose = {key: round(float(candidate[key]), 4) for key in ("x", "y", "yaw")}
                available = True
                reason = "Saved graph and robot pose are ready"
            else:
                reason = "Resume checkpoint has no robot pose"
        elif graph_available:
            graph_time = min(path.stat().st_mtime for path in graph_paths)
            map_time = max(path.stat().st_mtime for path in map_paths) if map_available else 0.0
            age_note = " and it predates the raster map" if map_time > graph_time + 1.0 else ""
            reason = f"Legacy pose graph{age_note}: robot must be placed at the original map start"
        return {
            "available": available,
            "legacy_available": bool(graph_available and not available),
            "reason": reason,
            "pose": pose,
            "graph_prefix": str(MAP_PREFIX),
            "map_available": map_available,
        }

    def resume_explore(self, mode: str) -> dict[str, object]:
        if self.status("explore", self.ros_nodes(), self.process_snapshot())["state"] != "stopped":
            raise RuntimeError("Stop Autonomous Explore before resuming")
        info = self.explore_resume_info()
        if mode == "saved_pose":
            if not info["available"]:
                raise RuntimeError(str(info["reason"]))
            pose = info["pose"]
            match_type = 2  # START_AT_GIVEN_POSE: continue mapping near saved pose.
            checkpoint = load_json_object(RESUME_CHECKPOINT_FILE) or {}
            expected_area = float(checkpoint.get("mapped_free_area_m2", 0.0))
        elif mode == "original_start":
            if not info["legacy_available"]:
                raise RuntimeError("No legacy pose graph is available")
            pose = {"x": 0.0, "y": 0.0, "yaw": 0.0}
            match_type = 1  # START_AT_FIRST_NODE
            expected_area = 0.0
        else:
            raise ValueError("Resume mode must be saved_pose or original_start")
        atomic_json_write(RESUME_REQUEST_FILE, {
            "version": 1,
            "graph_prefix": str(MAP_PREFIX),
            "match_type": match_type,
            "pose": pose,
            "expected_free_area_m2": expected_area,
            "created_at": time.time(),
        })
        try:
            result = self.start_with_dependencies("explore")
        except Exception:
            RESUME_REQUEST_FILE.unlink(missing_ok=True)
            raise
        return {"service": result, "resume": self.explore_resume_info(), "mode": mode}

    def snapshot(self) -> dict[str, object]:
        nodes = self.ros_nodes()
        processes = self.process_snapshot()
        services = [self.status(service_id, nodes, processes) for service_id in CATALOG]
        primary = [item for item in services if item["id"] in PRIMARY_SERVICES]
        healthy = sum(item["state"] in ("running", "external") for item in primary)
        states = {item["state"] for item in primary}
        if states & {"failed", "degraded"}:
            overall = "degraded"
        elif "starting" in states:
            overall = "starting"
        elif "stopping" in states:
            overall = "stopping"
        elif healthy:
            overall = "running"
        else:
            # Stopped and unavailable optional components are intentional
            # states; their individual rows retain the detailed indication.
            overall = "stopped"
        return {"services": services, "healthy": healthy, "total": len(primary), "state": overall, "health_monitor": GRAPH.diagnostic(), "timestamp": int(time.time())}

    def _safe_zero_motion(self) -> None:
        if GRAPH.publish_zero_motion():
            return
        try:
            subprocess.run(["bash", "-lc", ROS_PREFIX + "timeout 2 ros2 topic pub -r 20 /cmd_vel geometry_msgs/msg/Twist '{}' >/dev/null 2>&1"], timeout=3, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def start(self, service_id: str) -> dict[str, object]:
        definition = CATALOG[service_id]
        with self.lock:
            missing_requirements = self.missing_requirements(service_id)
            if missing_requirements:
                raise RuntimeError("Unavailable: " + ", ".join(missing_requirements))
            current = self.status(service_id, set())
            if current["state"] not in ("stopped", "failed"):
                return current
            mapping_requirements = {
                "save_map": MAPPERS,
                "save_pose_graph": ("slam_toolbox",),
                "save_pbstream": ("cartographer",),
            }
            if service_id in mapping_requirements:
                active_mappers = [value for value in mapping_requirements[service_id] if self.status(value, set())["state"] in ("running", "external", "degraded")]
                if not active_mappers:
                    required = "an active mapper" if service_id == "save_map" else CATALOG[mapping_requirements[service_id][0]].name
                    raise RuntimeError("Start " + required + " before saving")
            active = {value: self.status(value, set())["state"] for value in definition.conflicts}
            conflicts = [value for value, state in active.items() if state in ("running", "external", "starting", "degraded")]
            # Keyboard and gamepad are two front ends for the same manual
            # control role. Selecting one is an explicit request to hand over
            # from the other, so stop and zero the old input before launching
            # the new one. Autonomous navigation modes still require an
            # explicit stop and are never switched implicitly.
            manual_conflicts = [value for value in conflicts if definition.group == "manual" and CATALOG[value].group == "manual"]
            for conflict_id in manual_conflicts:
                self.stop(conflict_id)
            conflicts = [value for value in conflicts if value not in manual_conflicts]
            # Starting standard Nav2 after mapping is an intentional mode
            # transition. Stop and zero the mapper/manual controller first;
            # unrelated or future modes still require explicit handling.
            navigation_handover = [value for value in conflicts if service_id == "nav2" and CATALOG[value].group in ("manual", "mapping", "mode")]
            for conflict_id in navigation_handover:
                self.stop(conflict_id)
            conflicts = [value for value in conflicts if value not in navigation_handover]
            if conflicts:
                raise RuntimeError("Stop conflicting service(s): " + ", ".join(conflicts))
            missing = [value for value in definition.dependencies if self.status(value, set())["state"] == "stopped"]
            if missing:
                raise RuntimeError("Start required service(s): " + ", ".join(missing))
            if definition.children:
                errors = []
                for child_id in definition.children:
                    try: self.start(child_id)
                    except RuntimeError as error: errors.append(f"{child_id}: {error}")
                if errors: raise RuntimeError("; ".join(errors))
                return self.status(service_id, set())
            self.failures.pop(service_id, None)
            if definition.group == "mapping":
                # A previously failed mapper is historical once another mapper
                # has been selected successfully; do not leave the Mapping
                # mode indicator red for the rest of the manager session.
                for mapper_id in MAPPERS:
                    if mapper_id != service_id:
                        self.failures.pop(mapper_id, None)
            log = self._logfile(service_id).open("a", encoding="utf-8")
            log.write(f"\n{time.strftime('%Y-%m-%dT%H:%M:%S%z')} START {definition.name}\n")
            log.flush()
            process = subprocess.Popen(["/usr/bin/bash", "-lc", definition.command], cwd=str(ROOT), stdout=log, stderr=subprocess.STDOUT, start_new_session=True, text=True)
            log.close()
            self.processes[service_id] = process
            self._pidfile(service_id).write_text(f"{process.pid}\n")
            self.started_at[service_id] = time.time()
            return self.status(service_id, set())

    def stop(self, service_id: str) -> dict[str, object]:
        definition = CATALOG[service_id]
        with self.lock:
            if definition.children:
                if definition.motion_critical: self._safe_zero_motion()
                for child_id in reversed(definition.children): self.stop(child_id)
                if definition.motion_critical: self._safe_zero_motion()
                return self.status(service_id, set())
            if definition.motion_critical:
                # Zero before looking up ownership: a crashed launch parent can
                # leave a motor command active even though no managed PID remains.
                self._safe_zero_motion()
            pid = self._owned_pid(service_id)
            external_pid = None if pid else self._external_pid(definition.process_pattern)
            if not pid and not external_pid:
                if service_id == "explore":
                    MOTION_INHIBIT_FILE.unlink(missing_ok=True)
                return self.status(service_id, set())
            external_pgid = None
            if pid:
                process = self.processes.get(service_id)
                try:
                    os.killpg(pid, signal.SIGTERM)
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        # ROS launch can exit before all of its children.  Wait
                        # for the complete process group, not just the leader,
                        # otherwise an orphaned controller can survive a
                        # dashboard restart and compete with its replacement.
                        try:
                            os.killpg(pid, 0)
                        except OSError:
                            break
                        time.sleep(0.1)
                    else:
                        os.killpg(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            elif definition.stop_command:
                subprocess.run(["/usr/bin/bash", "-lc", definition.stop_command], cwd=str(ROOT), timeout=15, check=False)
            elif external_pid:
                try:
                    external_pgid = os.getpgid(external_pid)
                    os.killpg(external_pgid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            if external_pid:
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    try: os.kill(external_pid, 0)
                    except OSError: break
                    time.sleep(0.1)
                else:
                    if external_pgid is not None:
                        try: os.killpg(external_pgid, signal.SIGKILL)
                        except ProcessLookupError: pass
            self._pidfile(service_id).unlink(missing_ok=True)
            self.started_at.pop(service_id, None)
            process = self.processes.pop(service_id, None)
            if process is not None:
                try: process.wait(timeout=1)
                except subprocess.TimeoutExpired: pass
            # SIGTERM/SIGKILL above was requested by this manager.  It is an
            # intentional stop, not a service crash; a concurrent status poll
            # may have observed the non-zero signal return code meanwhile.
            self.failures.pop(service_id, None)
            if definition.motion_critical:
                # The stopped publisher may have queued one last command after
                # the first burst. Zero again only after its process is gone.
                self._safe_zero_motion()
            if service_id == "explore":
                MOTION_INHIBIT_FILE.unlink(missing_ok=True)
            return self.status(service_id, set())

    def action(self, service_id: str, action: str) -> dict[str, object]:
        if service_id not in CATALOG:
            raise KeyError(service_id)
        if action == "start":
            if service_id == "explore":
                RESUME_REQUEST_FILE.unlink(missing_ok=True)
                return self.start_with_dependencies(service_id)
            return self.start(service_id)
        if action == "stop": return self.stop(service_id)
        if action == "restart":
            if self.status(service_id, set())["state"] != "stopped": self.stop(service_id)
            return self.start(service_id)
        raise ValueError(action)

    def start_with_dependencies(self, service_id: str) -> dict[str, object]:
        definition = CATALOG[service_id]
        inhibit_motion = service_id == "explore"
        if inhibit_motion:
            MOTION_INHIBIT_FILE.write_text("explore\n", encoding="utf-8")
        try:
            nodes = self.ros_nodes()
            processes = self.process_snapshot()
            for dependency_id in definition.dependencies:
                state = str(self.status(dependency_id, nodes, processes)["state"])
                if state in ("unavailable", "degraded"):
                    raise RuntimeError(
                        f"Required service {dependency_id} is {state}; repair it before starting {service_id}"
                    )
                if state in ("stopped", "failed"):
                    self.start(dependency_id)
            return self.start(service_id)
        except Exception:
            if inhibit_motion:
                MOTION_INHIBIT_FILE.unlink(missing_ok=True)
            raise

    def save_and_stop_explore(self) -> dict[str, object]:
        state = self.status("explore", set())["state"]
        if state not in ("running", "external", "degraded", "starting"):
            raise RuntimeError("Autonomous Explore is not active")
        MAP_PREFIX.parent.mkdir(parents=True, exist_ok=True)
        errors: list[str] = []
        saved: list[str] = []
        telemetry = load_json_object(TELEMETRY_CACHE_FILE) or {}
        pose = telemetry.get("map_pose")
        explore_metrics = telemetry.get("explore")
        graph_paths = (MAP_PREFIX.with_suffix(".posegraph"), MAP_PREFIX.with_suffix(".data"))
        graph_before = {
            path: path.stat().st_mtime_ns if path.exists() else 0 for path in graph_paths
        }
        try:
            map_result = subprocess.run(
                [
                    "/usr/bin/bash", "-lc", ROS_PREFIX +
                    f"ros2 run nav2_map_server map_saver_cli -f '{MAP_PREFIX}' --free 0.196 --occ 0.65",
                ],
                cwd=str(ROOT), capture_output=True, text=True, timeout=25, check=False,
            )
            map_paths = (MAP_PREFIX.with_suffix(".yaml"), MAP_PREFIX.with_suffix(".pgm"))
            if map_result.returncode == 0 and all(path.is_file() for path in map_paths):
                saved.extend(str(path) for path in map_paths)
            else:
                errors.append((map_result.stderr or map_result.stdout or "Map files were not created").strip())

            graph_result = subprocess.run(
                [
                    "/usr/bin/bash", "-lc", ROS_PREFIX +
                    "ros2 service call /slam_toolbox/serialize_map "
                    f"slam_toolbox/srv/SerializePoseGraph \"{{filename: '{MAP_PREFIX}'}}\"",
                ],
                cwd=str(ROOT), capture_output=True, text=True, timeout=25, check=False,
            )
            graph_updated = all(
                path.is_file() and path.stat().st_size > 0 and
                path.stat().st_mtime_ns > graph_before[path]
                for path in graph_paths
            )
            if graph_result.returncode == 0 and graph_updated:
                saved.extend(str(path) for path in graph_paths)
            else:
                errors.append((graph_result.stderr or graph_result.stdout or "Pose graph files were not refreshed").strip())

            map_pose = pose if isinstance(pose, dict) else {}
            pose_fresh = bool(
                map_pose.get("available") and
                time.time() - float(map_pose.get("updated", 0)) <= 10.0
            )
            map_saved = all(str(path) in saved for path in map_paths)
            graph_saved = all(str(path) in saved for path in graph_paths)
            if map_saved and graph_saved and pose_fresh:
                metrics = explore_metrics if isinstance(explore_metrics, dict) else {}
                atomic_json_write(RESUME_CHECKPOINT_FILE, {
                    "version": 1,
                    "saved_at": time.time(),
                    "graph_prefix": str(MAP_PREFIX),
                    "pose": {
                        "x": float(map_pose["x"]),
                        "y": float(map_pose["y"]),
                        "yaw": float(map_pose["yaw"]),
                    },
                    "mapped_free_area_m2": float(metrics.get("mapped_free_area_m2", 0.0)),
                    "goals_reached": int(metrics.get("goals_reached", 0)),
                })
                saved.append(str(RESUME_CHECKPOINT_FILE))
            else:
                RESUME_CHECKPOINT_FILE.unlink(missing_ok=True)
                if not pose_fresh:
                    errors.append("Robot map pose was unavailable; resume checkpoint was not created")
        except (OSError, subprocess.TimeoutExpired) as error:
            errors.append(str(error))
        finally:
            stopped = self.stop("explore")
        return {
            "state": stopped["state"],
            "saved": saved,
            "errors": errors,
            "yaml": str(MAP_PREFIX.with_suffix(".yaml")),
        }

    def set_autostart(self, service_id: str, enabled: bool) -> dict[str, object]:
        if service_id not in CATALOG: raise KeyError(service_id)
        if enabled: self.autostart.add(service_id)
        else: self.autostart.discard(service_id)
        self._save_autostart()
        return self.status(service_id, set())

    def tail(self, service_id: str, lines: int = 12) -> list[str]:
        if service_id not in CATALOG: raise KeyError(service_id)
        if CATALOG[service_id].children:
            output = []
            for child_id in CATALOG[service_id].children:
                output.extend([f"[{child_id}] {line}" for line in self.tail(child_id, lines)])
            return output[-max(1, min(lines, 100)):]
        try:
            raw_lines = self._logfile(service_id).read_text(encoding="utf-8", errors="replace").splitlines()
            return [ANSI_ESCAPE_RE.sub("", line) for line in raw_lines[-max(1, min(lines, 100)):]]
        except OSError:
            return []

    def start_profile(self, profile: str) -> dict[str, object]:
        if profile != "standard": raise KeyError(profile)
        results, errors = [], []
        for service_id in STANDARD_PROFILE:
            try: results.append(self.start(service_id))
            except RuntimeError as error: errors.append({"service": service_id, "error": str(error)})
        return {"profile": profile, "services": results, "errors": errors}

    def stop_stack(self) -> dict[str, object]:
        stopped, errors = [], []
        for service_id in reversed(tuple(CATALOG)):
            if not CATALOG[service_id].motion_critical and service_id in ("telemetry", "dashboard_api", "kiosk"): continue
            if self._owned_pid(service_id):
                try: stopped.append(self.stop(service_id)["id"])
                except RuntimeError as error: errors.append({"service": service_id, "error": str(error)})
        return {"stopped": stopped, "errors": errors}

    def reboot_minimal_once(self) -> dict[str, object]:
        payload = self.arm_one_shot_minimal_boot()
        subprocess.Popen(["/usr/bin/bash", "-lc", "sleep 1; sudo /sbin/reboot"], start_new_session=True)
        return {"armed": payload, "rebooting": True}

    def standby_busy(self) -> bool:
        """True while an active nav/explore/mapping/manual-control task is
        running, so the idle-timeout monitor can leave it alone."""
        nodes = self.ros_nodes()
        processes = self.process_snapshot()
        for service_id in STANDBY_RESTORE_ORDER:
            if CATALOG[service_id].group not in STANDBY_BUSY_GROUPS:
                continue
            if self.status(service_id, nodes, processes)["state"] in ("running", "external", "degraded", "starting"):
                return True
        return False

    def standby_status(self) -> dict[str, object]:
        snapshot = load_json_object(STANDBY_SNAPSHOT_FILE)
        if snapshot is None:
            return {"standing_by": False, "busy": self.standby_busy()}
        return {
            "standing_by": True,
            "reason": snapshot.get("reason", "manual"),
            "entered_at": snapshot.get("entered_at", 0),
            "services": snapshot.get("services", []),
            "busy": False,
        }

    def set_arm_torque(self, enabled: bool) -> dict[str, object]:
        """Best-effort ARM_TORQUE serial command - NOT currently effective.

        This project originally targeted the legacy raw command protocol
        documented in ~/config_robot.py (HEAD/DEVICE_ID/checksum framing,
        used by ~/calibrate_arm.py). Live diagnosis on this robot proved
        that protocol is no longer implemented by the currently-flashed
        controller firmware: reading back the firmware version (the
        vendor's own read command) never receives a reply in that format at
        all - the serial link only carries continuous micro-ROS/XRCE-DDS
        session traffic (distinct 0x7E-delimited framing), regardless of
        what legacy command bytes are sent. There is also no ROS topic,
        service, or message field anywhere in this robot's ROS workspace
        that exposes arm torque control. In short: with the current
        firmware, there is currently no software-controllable way to cut
        real arm torque on this hardware. This method is kept, byte-correct
        and unit-tested, as a ready-to-use hook in case a future firmware
        update restores support for the legacy protocol - but it is
        deliberately NOT called from enter_standby/exit_standby, since
        invoking it today only adds a needless controller stop/restart
        cycle for zero actual effect.
        """
        with self.lock:
            controller_was_running = self.status("controller", set())["state"] in ("running", "external", "degraded", "starting")
            if controller_was_running:
                self.stop("controller")
            try:
                try:
                    import serial
                except ImportError as error:
                    raise RuntimeError(f"pyserial is not available: {error}") from error
                try:
                    with serial.Serial(str(ARM_SERIAL_DEVICE), 2000000, timeout=0.2) as connection:
                        time.sleep(0.1)  # Let the USB-serial adapter settle after opening.
                        connection.write(arm_torque_frame(enabled))
                        connection.flush()
                        # Match ~/calibrate_arm.py's own proven timing around
                        # set_arm_torque (a 0.5s pause after each toggle) so
                        # the firmware has a comfortable window to fully
                        # process the command before this connection closes
                        # and the port is handed back to micro_ros_agent.
                        time.sleep(0.5)
                except (OSError, serial.SerialException) as error:
                    raise RuntimeError(f"Arm torque command failed: {error}") from error
            finally:
                if controller_was_running:
                    self.start("controller")
            return {"ok": True, "torque_enabled": enabled, "controller_restarted": controller_was_running}

    def enter_standby(self, reason: str = "manual") -> dict[str, object]:
        if load_json_object(STANDBY_SNAPSHOT_FILE) is not None:
            raise RuntimeError("Already in standby")
        nodes = self.ros_nodes()
        processes = self.process_snapshot()
        running_before = [
            service_id for service_id in STANDBY_RESTORE_ORDER
            if self.status(service_id, nodes, processes)["state"] in ("running", "external", "degraded", "starting")
        ]
        # Persist the snapshot before stopping anything, so a crash mid-stop
        # still leaves enough information to restore the same mode later.
        atomic_json_write(STANDBY_SNAPSHOT_FILE, {
            "reason": reason, "entered_at": time.time(), "services": running_before,
        })
        stopped, errors = [], []
        for service_id in reversed(running_before):
            try:
                if service_id == "explore":
                    # Save the pose graph/map before tearing explore down so
                    # a forced standby mid-exploration can resume cleanly.
                    self.save_and_stop_explore()
                    stopped.append("explore")
                else:
                    stopped.append(self.stop(service_id)["id"])
            except RuntimeError as error:
                errors.append({"service": service_id, "error": str(error)})
        # Real arm torque cut is NOT called here: this hardware's current
        # firmware doesn't implement the legacy command protocol that would
        # be needed (see set_arm_torque's docstring for the live evidence).
        # Stopping the "arm" ROS status node above is the only real effect
        # standby currently has on the arm.
        return {"standing_by": True, "reason": reason, "stopped": stopped, "errors": errors, "restore": running_before}

    def exit_standby(self) -> dict[str, object]:
        snapshot = load_json_object(STANDBY_SNAPSHOT_FILE)
        if snapshot is None:
            return {"standing_by": False, "already_awake": True}
        STANDBY_SNAPSHOT_FILE.unlink(missing_ok=True)
        services_to_restore = {value for value in snapshot.get("services", []) if value in CATALOG}
        restored, errors = [], []
        # Waking is a direct, explicit user action (touch/voice), not an
        # unattended crash respawn, so relaunching motion-critical services
        # here is intentional and consistent with that action.
        for service_id in STANDBY_RESTORE_ORDER:
            if service_id not in services_to_restore or service_id == "explore":
                continue
            try:
                restored.append(self.start(service_id)["id"])
            except RuntimeError as error:
                errors.append({"service": service_id, "error": str(error)})
        if "explore" in services_to_restore:
            try:
                resume_info = self.explore_resume_info()
                if resume_info["available"]:
                    self.resume_explore("saved_pose")
                else:
                    self.start_with_dependencies("explore")
                restored.append("explore")
            except RuntimeError as error:
                errors.append({"service": "explore", "error": str(error)})
        return {"standing_by": False, "restored": restored, "errors": errors}


MANAGER = ServiceManager()


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, payload: object) -> None:
        body = json.dumps(payload).encode()
        try:
            self.send_response(status); self.send_header("Content-Type", "application/json"); self.send_header("Cache-Control", "no-store"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self) -> None:
        if not secrets.compare_digest(self.headers.get("X-M3-Service-Token", ""), SERVICE_TOKEN):
            return self._json(403, {"error": "Forbidden"})
        parts = [unquote(value) for value in self.path.split("?", 1)[0].strip("/").split("/") if value]
        try:
            if parts == ["v1", "services"]: return self._json(200, MANAGER.snapshot())
            if parts == ["v1", "network", "modes"]: return self._json(200, MANAGER.network_modes())
            if parts == ["v1", "standby"]: return self._json(200, MANAGER.standby_status())
            if parts == ["v1", "standby", "config"]: return self._json(200, get_standby_config())
            if len(parts) == 3 and parts[:2] == ["v1", "services"]: return self._json(200, MANAGER.status(parts[2]))
            if len(parts) == 4 and parts[:2] == ["v1", "services"] and parts[3] == "logs": return self._json(200, {"lines": MANAGER.tail(parts[2])})
            self._json(404, {"error": "Not found"})
        except KeyError: self._json(404, {"error": "Unknown service"})

    def do_POST(self) -> None:
        if not secrets.compare_digest(self.headers.get("X-M3-Service-Token", ""), SERVICE_TOKEN):
            return self._json(403, {"error": "Forbidden"})
        parts = [unquote(value) for value in self.path.split("?", 1)[0].strip("/").split("/") if value]
        try:
            length = min(int(self.headers.get("Content-Length", "0")), 4096)
            body = json.loads(self.rfile.read(length) or b"{}")
            if len(parts) == 4 and parts[:2] == ["v1", "services"] and parts[3] in ("start", "stop", "restart"):
                return self._json(200, MANAGER.action(parts[2], parts[3]))
            if len(parts) == 4 and parts[:2] == ["v1", "services"] and parts[3] == "autostart":
                return self._json(200, MANAGER.set_autostart(parts[2], bool(body.get("enabled"))))
            if parts == ["v1", "network", "modes"]: return self._json(200, MANAGER.set_network_mode(str(body.get("adapter", "")), str(body.get("mode", ""))))
            if parts == ["v1", "profiles", "standard", "start"]: return self._json(200, MANAGER.start_profile("standard"))
            if parts == ["v1", "profiles", "minimal-once", "reboot"]: return self._json(200, MANAGER.reboot_minimal_once())
            if parts == ["v1", "stack", "stop"] and body.get("confirm") is True: return self._json(200, MANAGER.stop_stack())
            if parts == ["v1", "explore", "save-stop"]: return self._json(200, MANAGER.save_and_stop_explore())
            if parts == ["v1", "explore", "resume"]: return self._json(200, MANAGER.resume_explore(str(body.get("mode", "saved_pose"))))
            if parts == ["v1", "standby", "enter"]: return self._json(200, MANAGER.enter_standby(str(body.get("reason", "manual"))))
            if parts == ["v1", "standby", "exit"]: return self._json(200, MANAGER.exit_standby())
            if parts == ["v1", "standby", "config"]: return self._json(200, set_standby_config(body.get("idle_timeout_minutes")))
            self._json(404, {"error": "Not found"})
        except (KeyError, ValueError, json.JSONDecodeError) as error: self._json(400, {"error": str(error)})
        except RuntimeError as error: self._json(409, {"error": str(error)})

    def log_message(self, fmt: str, *args: object) -> None:
        return


def main() -> None:
    GRAPH.start()
    MANAGER.clear_stale_explore_inhibit()
    server = ThreadingHTTPServer(("127.0.0.1", 8766), Handler)
    one_shot = MANAGER._load_one_shot_boot_profile()
    if one_shot is not None:
        ordered_autostart = list(one_shot)
        MANAGER._clear_one_shot_boot_profile()
    else:
        ordered_autostart = [service_id for service_id in STANDARD_PROFILE if service_id in MANAGER.autostart]
        ordered_autostart.extend(sorted(MANAGER.autostart - set(ordered_autostart)))
    for service_id in ordered_autostart:
        try: MANAGER.start(service_id)
        except RuntimeError: pass
    threading.Thread(target=MANAGER._watchdog_loop, name="service-crash-watchdog", daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()

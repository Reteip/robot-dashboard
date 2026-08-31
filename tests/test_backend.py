import json
import contextlib
import math
import sqlite3
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import server
import telemetry
from geometry_msgs.msg import PoseStamped


@contextlib.contextmanager
def map_workspace():
    """Isolated live map, profile store and marker library.

    Yields the map directory with a saved raster already in place, so tests
    start from the state the robot is in right after a map save.
    """
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "latest.yaml").write_text("image: latest.pgm\nresolution: 0.05\n", encoding="utf-8")
        (root / "latest.pgm").write_bytes(b"P5\n# original\n")
        with mock.patch.object(server, "MAP_OUTPUT", root / "latest"), \
             mock.patch.object(server, "MAP_PROFILES_DIR", root / "profiles"), \
             mock.patch.object(server, "MAP_PROFILE_INDEX", root / "map-profiles.json"), \
             mock.patch.object(server, "NAVIGATION_LIBRARY", root / "library.json"), \
             mock.patch.object(server, "robot_telemetry", return_value={"ros_graph": {"names": []}}):
            yield root


class TelemetryMathTests(unittest.TestCase):
    def test_jpeg_dimensions_reads_tracking_frame_header(self):
        payload = b"\xff\xd8\xff\xc0\x00\x11\x08\x01\xe0\x02\x80\x03\x01\x11\x00\x02\x11\x00\x03\x11\x00"
        self.assertEqual((640, 480), telemetry.jpeg_dimensions(payload))
        with self.assertRaises(ValueError):
            telemetry.jpeg_dimensions(b"not-jpeg")

    def test_occupancy_frontiers_returns_bounded_cluster_centroids(self):
        width = height = 20
        values = [-1] * (width * height)
        for y in range(5, 15):
            for x in range(5, 15):
                values[y * width + x] = 0

        markers = telemetry.occupancy_frontiers(
            values, width, height, 0.1, (-1.0, -1.0, 0.0)
        )

        self.assertEqual(1, len(markers))
        self.assertAlmostEqual(0.0, markers[0]["x"], places=1)
        self.assertAlmostEqual(0.0, markers[0]["y"], places=1)
        self.assertGreaterEqual(markers[0]["size"], 8)

    def test_explore_status_is_parsed_into_live_telemetry(self):
        class Collector:
            data = {"explore": {"sequence": 2}}

            def touch(self):
                self.touched = True

            def get_logger(self):
                return mock.Mock()

        collector = Collector()
        message = telemetry.String(data=json.dumps({
            "state": "VALIDATING",
            "reason": "checking candidate paths",
            "goals_reached": 3,
            "meaningful_frontiers": 4,
        }))

        telemetry.TelemetryNode.on_explore_status(collector, message)

        self.assertEqual("VALIDATING", collector.data["explore"]["state"])
        self.assertEqual(3, collector.data["explore"]["sequence"])
        self.assertTrue(collector.data["explore"]["available"])

    def test_camera_frame_cache_is_atomic_and_rate_limited(self):
        payload = b"\xff\xd8\xff\xc0\x00\x11\x08\x01\xe0\x02\x80\x03\x01\x11\x00\x02\x11\x00\x03\x11\x00"
        message = telemetry.CompressedImage(data=payload)

        class Collector:
            data = {"camera": {"sequence": 0}}
            camera_last_cache = -1.0

            def touch(self):
                self.touched = True

            def get_logger(self):
                return mock.Mock()

        collector = Collector()
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "camera.jpg"
            with mock.patch.object(telemetry, "CAMERA_IMAGE", image), \
                 mock.patch("telemetry.time.monotonic", side_effect=[10.0, 10.1]):
                telemetry.TelemetryNode.on_camera_image(collector, message)
                telemetry.TelemetryNode.on_camera_image(collector, message)
            self.assertEqual(payload, image.read_bytes())
            self.assertEqual(1, collector.data["camera"]["sequence"])
            self.assertEqual("rgb", collector.data["camera"]["source"])
            self.assertEqual((640, 480), (
                collector.data["camera"]["width"], collector.data["camera"]["height"]))

    def test_invalid_camera_frames_are_rate_limited(self):
        class Collector:
            data = {"camera": {"sequence": 0}}
            camera_last_cache = -1.0
            camera_last_warning = -30.0
            logger = mock.Mock()

            def get_logger(self):
                return self.logger

        collector = Collector()
        message = telemetry.CompressedImage(data=b"not-jpeg")
        with mock.patch("telemetry.time.monotonic", side_effect=[10.0, 10.1, 10.6]), \
             mock.patch("telemetry.jpeg_dimensions", side_effect=ValueError("not a JPEG image")) as dimensions:
            telemetry.TelemetryNode.on_camera_image(collector, message)
            telemetry.TelemetryNode.on_camera_image(collector, message)
            telemetry.TelemetryNode.on_camera_image(collector, message)

        self.assertEqual(2, dimensions.call_count)
        collector.logger.warning.assert_called_once_with(
            "Could not cache camera frame: not a JPEG image")

    def test_display_wake_is_x11_only_and_never_calls_face_api(self):
        logger = mock.Mock()
        controller = telemetry.DisplayWakeController(logger)
        completed = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch("telemetry.subprocess.run", return_value=completed) as run:
            controller._wake()
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual([["xset", "s", "reset"], ["xset", "dpms", "force", "on"]], commands)
        self.assertTrue(all("face" not in " ".join(command) for command in commands))

    def test_display_probe_follows_gnome_idle_timeout_and_dpms(self):
        logger = mock.Mock()
        controller = telemetry.DisplayWakeController(logger)
        results = (
            mock.Mock(returncode=0, stdout="uint32 480\n", stderr=""),
            mock.Mock(returncode=0, stdout="(uint64 480001,)\n", stderr=""),
            mock.Mock(returncode=0, stdout="Monitor is On\n", stderr=""),
        )
        with mock.patch("telemetry.subprocess.run", side_effect=results):
            controller._probe_standby()
        self.assertTrue(controller.is_standby())
        self.assertEqual(480, controller.idle_timeout_seconds)

    def test_robot_activity_clears_display_and_light_standby(self):
        controller = telemetry.DisplayWakeController(mock.Mock())
        controller.standby = True
        controller.last_wake = 10.0
        with mock.patch("telemetry.time.monotonic", return_value=11.0):
            controller.update(True)
        self.assertFalse(controller.is_standby())

    def test_manual_light_preset_is_published_and_pauses_for_voice(self):
        class Collector:
            data = {"light": {"preset": "auto"}, "speech": {"state": "idle"}}
            light_state_mtime = -1.0
            light_last_publish = -1.0
            light_auto_reset_pending = False
            dashboard_light_pub = mock.Mock()
            publish_dashboard_light = telemetry.TelemetryNode.publish_dashboard_light

            def touch(self):
                self.touched = True

            def get_logger(self):
                return mock.Mock()

        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "light.json"
            state.write_text(json.dumps({
                "preset": "bright-white", "label": "Bright white", "brightness": 50,
            }))
            collector = Collector()
            with mock.patch.object(telemetry, "DASHBOARD_LIGHT_STATE", state), \
                 mock.patch("telemetry.time.monotonic", return_value=10.0):
                telemetry.TelemetryNode.update_dashboard_light(collector)
            message = collector.dashboard_light_pub.publish.call_args.args[0]
            self.assertEqual((127.5, 127.5, 127.5, 255.0), (message.r, message.g, message.b, message.a))
            collector.data["speech"]["state"] = "speaking"
            with mock.patch.object(telemetry, "DASHBOARD_LIGHT_STATE", state), \
                 mock.patch("telemetry.time.monotonic", return_value=13.0):
                telemetry.TelemetryNode.update_dashboard_light(collector)
            self.assertEqual(1, collector.dashboard_light_pub.publish.call_count)

    def test_motion_inhibit_stops_gesture_and_discards_requests(self):
        class Collector:
            wiggle_started = 1.0
            stop_angry_wiggle = mock.Mock()

        collector = Collector()
        with tempfile.TemporaryDirectory() as directory:
            inhibit = Path(directory) / "motion-inhibit"
            inhibit.write_text("explore\n")
            requests = Path(directory) / "requests"
            requests.mkdir()
            request = requests / "gesture.json"
            request.write_text("{}")
            with mock.patch.object(telemetry, "MOTION_INHIBIT_FILE", inhibit), \
                 mock.patch.object(telemetry, "DASHBOARD_MOTION_REQUEST_DIR", requests):
                telemetry.TelemetryNode.update_angry_wiggle(collector)
            collector.stop_angry_wiggle.assert_called_once()
            self.assertFalse(request.exists())

    def test_manual_light_turns_off_for_standby_and_restores_selection(self):
        class Display:
            standby = True

            def is_standby(self):
                return self.standby

        class Collector:
            data = {
                "light": {"preset": "warm-white", "brightness": 100},
                "speech": {"state": "idle"},
                "display_activity": {"active": False},
            }
            display_wake = Display()
            light_state_mtime = -1.0
            light_last_publish = -1.0
            light_auto_reset_pending = False
            light_standby = False
            dashboard_light_pub = mock.Mock()
            publish_dashboard_light = telemetry.TelemetryNode.publish_dashboard_light

            def touch(self):
                pass

            def get_logger(self):
                return mock.Mock()

        collector = Collector()
        with mock.patch.object(telemetry, "DASHBOARD_LIGHT_STATE", Path("/missing")), \
             mock.patch("telemetry.time.monotonic", return_value=10.0):
            telemetry.TelemetryNode.update_dashboard_light(collector)
        off = collector.dashboard_light_pub.publish.call_args.args[0]
        self.assertEqual((0.0, 0.0, 0.0, 255.0), (off.r, off.g, off.b, off.a))
        self.assertTrue(collector.data["light"]["standby"])

        collector.display_wake.standby = False
        with mock.patch.object(telemetry, "DASHBOARD_LIGHT_STATE", Path("/missing")), \
             mock.patch("telemetry.time.monotonic", return_value=11.0):
            telemetry.TelemetryNode.update_dashboard_light(collector)
        restored = collector.dashboard_light_pub.publish.call_args.args[0]
        self.assertEqual((255.0, 190.0, 115.0, 255.0),
                         (restored.r, restored.g, restored.b, restored.a))
        self.assertFalse(collector.data["light"]["standby"])

    def test_battery_curve_endpoints_and_interpolation(self):
        self.assertEqual(telemetry.battery_percent(9.5), 0)
        self.assertEqual(telemetry.battery_percent(12.8), 100)
        self.assertEqual(telemetry.battery_percent(10.28), 0)
        self.assertEqual(telemetry.battery_percent(11.50), 55)
        self.assertEqual(telemetry.battery_percent(12.41), 97)

    def test_battery_estimator_filters_spikes_without_changing_raw_range(self):
        estimator = telemetry.BatteryEstimator()
        self.assertEqual(12.42, estimator.update(12.42))
        self.assertAlmostEqual(12.42, estimator.update(12.41), places=2)
        # A one-sample 0.8 V dip is rejected by the median window.
        self.assertAlmostEqual(12.42, estimator.update(11.62), places=2)
        self.assertIsNone(telemetry.BatteryEstimator().update(14.0))

    def test_quaternion_to_euler_identity(self):
        self.assertEqual(telemetry.quaternion_to_euler(0, 0, 0, 1), [0.0, 0.0, 0.0])

    def test_quaternion_to_euler_yaw(self):
        half = math.radians(45)
        self.assertEqual(telemetry.quaternion_to_euler(0, 0, math.sin(half), math.cos(half)), [0.0, 0.0, 90.0])

    def test_angry_wiggle_is_balanced_and_stops(self):
        self.assertEqual(0.22, telemetry.angry_wiggle_velocity(0.0))
        self.assertEqual(-0.22, telemetry.angry_wiggle_velocity(0.4))
        self.assertEqual(0.22, telemetry.angry_wiggle_velocity(1.1))
        self.assertEqual(-0.22, telemetry.angry_wiggle_velocity(1.5))
        self.assertIsNone(telemetry.angry_wiggle_velocity(2.1))
        impulse = sum(velocity * duration for velocity, duration in telemetry.ANGRY_WIGGLE_PHASES)
        self.assertAlmostEqual(0.0, impulse)

    def test_talking_motion_forms_a_repeatable_balanced_cadence(self):
        for action in ("talk-rock", "talk-recoil"):
            phases = telemetry.MOTION_PROFILES[action]
            self.assertAlmostEqual(0.0, sum(linear * duration for linear, _, duration in phases))
            self.assertAlmostEqual(0.0, sum(angular * duration for _, angular, duration in phases))
            duration = telemetry.motion_profile_duration(action)
            self.assertGreater(duration, 0.5)
            self.assertIsNotNone(telemetry.motion_velocity(action, 0.1 % duration))

    def test_red_lunge_moves_five_centimetres_and_returns(self):
        phases = telemetry.MOTION_PROFILES["red-lunge"]
        self.assertAlmostEqual(0.05, phases[0][0] * phases[0][2])
        self.assertAlmostEqual(0.0, sum(linear * duration for linear, _, duration in phases))
        self.assertEqual((0.08, 0.0), telemetry.motion_velocity("red-lunge", 0.1))
        self.assertEqual((-0.08, 0.0), telemetry.motion_velocity("red-lunge", 0.9))
        self.assertIsNone(telemetry.motion_velocity("red-lunge", 1.5))

    def test_hiccup_jolt_is_tiny_fast_and_balanced(self):
        phases = telemetry.MOTION_PROFILES["hiccup-jolt"]
        self.assertAlmostEqual(0.0048, phases[0][0] * phases[0][2])
        self.assertAlmostEqual(0.0, sum(linear * duration for linear, _, duration in phases))
        self.assertLessEqual(sum(duration for _, _, duration in phases), 0.16)

    def test_wake_stretch_wiggles_and_returns_to_its_start(self):
        phases = telemetry.MOTION_PROFILES["wake-stretch"]
        self.assertAlmostEqual(0.0, sum(linear * duration for linear, _, duration in phases))
        self.assertAlmostEqual(0.0, sum(angular * duration for _, angular, duration in phases))
        self.assertTrue(any(abs(linear) > 0 for linear, _, _ in phases))
        self.assertTrue(any(abs(angular) > 0 for _, angular, _ in phases))

    def test_velocity_command_is_recorded_as_activity(self):
        class Collector:
            data = {"command": {"sequence": 4}}

            def touch(self):
                self.touched = True

        collector = Collector()
        message = telemetry.Twist()
        message.linear.x = 0.25
        message.angular.z = -0.4
        telemetry.TelemetryNode.on_command(collector, message)
        self.assertTrue(collector.touched)
        self.assertEqual(collector.data["command"]["sequence"], 5)
        self.assertTrue(collector.data["command"]["active"])
        self.assertEqual(collector.data["command"]["linear_x"], 0.25)

    def test_occupancy_grid_is_rendered_as_a_displayable_png(self):
        png, width, height = telemetry.occupancy_grid_png(
            [-1, 0, 100, 0, 50, 100], 3, 2, max_dimension=2
        )
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual((width, height), (2, 1))
        self.assertEqual(struct.unpack(">II", png[16:24]), (2, 1))

    def test_live_map_save_uses_nav2_and_reports_output_files(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(server, "MAP_OUTPUT", Path(directory) / "latest"), \
             mock.patch("server.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="saved", stderr="")
            server.MAP_OUTPUT.with_suffix(".yaml").write_text("image: latest.pgm\n")
            server.MAP_OUTPUT.with_suffix(".pgm").write_bytes(b"P5\n")
            result = server.save_live_map()
        self.assertTrue(result["ok"])
        self.assertIn("map_saver_cli", run.call_args.args[0])

    def test_navigation_pose_payload_converts_yaw_to_quaternion(self):
        pose = server.navigation_pose_payload(1.25, -0.5, math.pi / 2)
        self.assertEqual(pose["header"]["frame_id"], "map")
        self.assertEqual(pose["pose"]["position"]["x"], 1.25)
        self.assertAlmostEqual(pose["pose"]["orientation"]["z"], math.sqrt(0.5), places=5)

    def test_navigation_goal_uses_nav2_action(self):
        process = mock.Mock()
        process.poll.return_value = 0
        action_info = mock.Mock(returncode=0, stdout="Action servers: 1\n", stderr="")
        with mock.patch("server.navigation_preflight"), \
             mock.patch("server.robot_telemetry", return_value={"navigation": {"state": "idle"}}), \
             mock.patch("server.subprocess.run", return_value=action_info), \
             mock.patch("server.subprocess.Popen", return_value=process) as popen:
            result = server.navigation_command("goal", 1.0, 2.0, 0.0)
        self.assertTrue(result["ok"])
        self.assertIn("/navigate_to_pose", popen.call_args.args[0])

    def test_navigation_waypoints_use_installed_follower_action(self):
        process = mock.Mock()
        process.poll.return_value = 0
        route = [
            {"x": 1.0, "y": 2.0, "yaw": 0.0},
            {"x": 3.0, "y": 4.0, "yaw": math.pi / 2},
        ]
        action_info = mock.Mock(returncode=0, stdout="Action servers: 1\n", stderr="")
        with mock.patch("server.navigation_preflight"), \
             mock.patch("server.robot_telemetry", return_value={"navigation": {"state": "idle"}}), \
             mock.patch("server.subprocess.run", return_value=action_info), \
             mock.patch("server.subprocess.Popen", return_value=process) as popen:
            result = server.navigation_command("waypoints", waypoints=route)
        command = popen.call_args.args[0]
        self.assertEqual(result["count"], 2)
        self.assertIn("/follow_waypoints", command)
        self.assertIn("nav2_msgs/action/FollowWaypoints", command)
        self.assertIn('"poses":', command[5])

    def test_empty_waypoint_route_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "at least one waypoint"):
            server.navigation_command("waypoints", waypoints=[])

    def test_navigation_rejects_goal_when_action_server_is_absent(self):
        action_info = mock.Mock(returncode=0, stdout="Action servers: 0\n", stderr="")
        with mock.patch("server.navigation_preflight"), mock.patch("server.subprocess.run", return_value=action_info):
            with self.assertRaisesRegex(RuntimeError, "Nav2 is not ready"):
                server.navigation_command("goal", 1.0, 2.0, 0.0)

    def test_replacing_active_route_cancels_before_new_target(self):
        process = mock.Mock(pid=123)
        process.poll.return_value = None
        replacement = mock.Mock()
        replacement.poll.return_value = 0
        action_info = mock.Mock(returncode=0, stdout="Action servers: 1\n", stderr="")
        with mock.patch.object(server, "NAVIGATION_GOAL_PROCESS", process), \
             mock.patch("server.navigation_preflight"), \
             mock.patch("server.robot_telemetry", return_value={"navigation": {"state": "navigating"}}), \
             mock.patch("server.navigation_action_available", return_value=True), \
             mock.patch("server.cancel_navigation_actions") as cancel, \
             mock.patch("server.os.killpg"), \
             mock.patch("server.subprocess.Popen", return_value=replacement):
            server.navigation_command("goal", 1, 2, 0)
        cancel.assert_called_once_with(False)

    def test_cancel_contacts_all_actions_and_zeroes_motion(self):
        completed = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch("server.subprocess.run", return_value=completed) as run:
            contacted = server.cancel_navigation_actions(True)
        self.assertEqual(contacted, ["navigate_to_pose", "follow_waypoints", "navigate_through_poses"])
        commands = [call.args[0] for call in run.call_args_list]
        self.assertTrue(any("/cmd_vel" in command for command in commands))

    def test_navigation_preflight_requires_map_and_fresh_localization(self):
        with mock.patch("server.robot_telemetry", return_value={"available": True, "map": {"available": False}}):
            with self.assertRaisesRegex(RuntimeError, "map is not loaded"):
                server.navigation_preflight(False)
        no_amcl = {"available": True, "map": {"available": True}, "ros_graph": {"names": ["/map_server"]}}
        with mock.patch("server.robot_telemetry", return_value=no_amcl):
            with self.assertRaisesRegex(RuntimeError, "AMCL is not ready"):
                server.navigation_preflight(False, require_amcl=True)
        stale = {
            "available": True, "map": {"available": True},
            "map_pose": {"available": True, "updated": time.time() - 10},
        }
        with mock.patch("server.robot_telemetry", return_value=stale):
            with self.assertRaisesRegex(RuntimeError, "wait for LOCALIZED"):
                server.navigation_preflight(True)

    def test_navigation_library_persists_named_targets_and_routes(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(server, "NAVIGATION_LIBRARY", Path(directory) / "library.json"):
            target = server.save_navigation_item("Kitchen", "target", {"x": 1, "y": 2, "yaw": 0.5})
            route = server.save_navigation_item("Patrol", "route", waypoints=[{"x": 3, "y": 4, "yaw": 1}])
            self.assertEqual(["Kitchen", "Patrol"], [item["name"] for item in route["items"]])
            self.assertEqual("target", target["item"]["kind"])
            restarted = server.navigation_library()
            self.assertEqual(2, len(restarted["items"]))
            deleted = server.delete_navigation_item("Kitchen", "target")
            self.assertEqual(["Patrol"], [item["name"] for item in deleted["items"]])

    def test_map_profile_keeps_marker_identity_when_the_map_is_refined(self):
        with map_workspace() as workspace:
            server.capture_map_profile("Home")
            server.save_navigation_item("Kitchen", "target", {"x": 1, "y": 2, "yaw": 0.5})
            bound = server.navigation_library()["items"][0]["map_id"]

            # Refining the house rewrites the raster; the profile absorbs it.
            (workspace / "latest.pgm").write_bytes(b"P5\n# refined\n")
            server.capture_map_profile("Home", bound)

            self.assertEqual("home", bound)
            self.assertEqual(bound, server.navigation_map_id())
            self.assertEqual([bound], [item["map_id"] for item in server.navigation_library()["items"]])
            self.assertEqual(b"P5\n# refined\n", (workspace / "profiles/home/latest.pgm").read_bytes())

    def test_first_capture_adopts_markers_orphaned_by_the_raster_hash(self):
        with map_workspace():
            server.save_navigation_item("Desk", "target", {"x": 0, "y": 0, "yaw": 0})
            stale = server.navigation_library()["items"][0]["map_id"]

            captured = server.capture_map_profile("Home")

            adopted = server.navigation_library()["items"][0]
            self.assertEqual(1, captured["adopted_markers"])
            self.assertEqual("home", adopted["map_id"])
            self.assertEqual(stale, adopted["source_map_id"])

    def test_activating_a_profile_restores_its_raster_and_pose_graph(self):
        with map_workspace() as workspace:
            (workspace / "latest.posegraph").write_bytes(b"graph-home")
            server.capture_map_profile("Home")
            (workspace / "latest.pgm").write_bytes(b"P5\n# garage\n")
            (workspace / "latest.posegraph").write_bytes(b"graph-garage")
            server.capture_map_profile("Garage")

            result = server.activate_map_profile("home")

            self.assertEqual(b"graph-home", (workspace / "latest.posegraph").read_bytes())
            self.assertEqual("home", server.active_map_profile_id())
            self.assertTrue(result["profiles"]["profiles"][1]["active"])

    def test_map_profiles_are_not_swapped_under_a_running_mapper(self):
        with map_workspace():
            server.capture_map_profile("Home")
            server.capture_map_profile("Garage")
            with mock.patch.object(server, "robot_telemetry", return_value={
                "ros_graph": {"names": ["/slam_toolbox", "/odom"]},
            }):
                with self.assertRaises(RuntimeError) as raised:
                    server.activate_map_profile("home")
        self.assertIn("/slam_toolbox", str(raised.exception))

    def test_deleting_a_profile_forgets_only_its_own_markers(self):
        with map_workspace():
            server.capture_map_profile("Home")
            server.save_navigation_item("Kitchen", "target", {"x": 1, "y": 1, "yaw": 0})
            server.capture_map_profile("Garage")
            server.save_navigation_item("Workbench", "target", {"x": 2, "y": 2, "yaw": 0})

            result = server.delete_map_profile("garage")

            self.assertEqual(1, result["removed_markers"])
            self.assertEqual(["Kitchen"], [item["name"] for item in server.navigation_library()["items"]])
            self.assertEqual("home", server.read_map_profile_index()["default"])

    def test_each_map_keeps_exactly_one_dock_marker(self):
        with map_workspace():
            server.capture_map_profile("Home")
            server.save_navigation_item("Old dock", "target", {"x": 1, "y": 1, "yaw": 0}, role="dock")
            server.save_navigation_item("Hall dock", "target", {"x": 2, "y": 2, "yaw": 3}, role="dock")

            dock = server.dock_navigation_item()

            self.assertEqual("Hall dock", dock["name"])
            self.assertEqual(["place", "dock"], [item["role"] for item in server.navigation_library()["items"]])
            with self.assertRaises(ValueError):
                server.save_navigation_item("Route dock", "route", waypoints=[{"x": 0, "y": 0, "yaw": 0}], role="dock")

    def test_boot_loads_the_default_map_without_destroying_new_work(self):
        with map_workspace() as workspace:
            server.capture_map_profile("Home")
            server.capture_map_profile("Garage")
            server.set_default_map_profile("home")

            # A live map that belongs to Garage is safe to replace.
            self.assertEqual({"loaded": True, "profile": "home"}, server.ensure_default_map_profile_loaded())
            self.assertEqual("home", server.active_map_profile_id())

            # An unsaved live map is the only copy and must survive.
            server.write_map_profile_index({**server.read_map_profile_index(), "active": ""})
            (workspace / "latest.pgm").write_bytes(b"P5\n# unsaved survey\n")
            result = server.ensure_default_map_profile_loaded()

            self.assertFalse(result["loaded"])
            self.assertEqual(b"P5\n# unsaved survey\n", (workspace / "latest.pgm").read_bytes())

    def test_amcl_confidence_is_reported_with_the_same_limits_as_the_gate(self):
        class Collector:
            data = {"localization": {}}
            def touch(self): self.touched = True

        def report(x_var, y_var, yaw_var):
            collector = Collector()
            message = telemetry.PoseWithCovarianceStamped()
            covariance = list(message.pose.covariance)
            covariance[0], covariance[7], covariance[35] = x_var, y_var, yaw_var
            message.pose.covariance = covariance
            telemetry.TelemetryNode.on_amcl_pose(collector, message)
            return collector.data["localization"]

        confident = report(0.0025, 0.0025, 0.0025)
        self.assertEqual(("good", True), (confident["quality"], confident["trusted"]))
        self.assertEqual(0.05, confident["x_std"])

        drifting = report(0.09, 0.09, 0.0025)
        self.assertEqual(("weak", True), (drifting["quality"], drifting["trusted"]))

        # Past the limit the dashboard refuses before Nav2 is even asked.
        lost = report(0.25, 0.25, 0.0025)
        self.assertEqual(("lost", False), (lost["quality"], lost["trusted"]))
        self.assertGreater(lost["x_std"], telemetry.LOCALIZATION_POSITION_STD_LIMIT)

        unusable = report(-1.0, 0.0025, 0.0025)
        self.assertEqual("lost", unusable["quality"])
        self.assertIsNone(unusable["x_std"])

    def test_navigation_refuses_goals_while_localization_is_untrusted(self):
        telemetry_payload = {
            "available": True,
            "map": {"available": True},
            "ros_graph": {"names": ["/amcl"]},
            "map_pose": {"available": True, "updated": time.time()},
            "localization": {"available": True, "trusted": False, "quality": "lost", "reason": "Pose spread is too wide to drive on"},
        }
        with mock.patch.object(server, "robot_telemetry", return_value=telemetry_payload):
            with self.assertRaises(RuntimeError) as raised:
                server.navigation_preflight(True)
            telemetry_payload["localization"] = {"available": True, "trusted": True, "quality": "weak"}
            server.navigation_preflight(True)
        self.assertIn("Pose spread is too wide to drive on", str(raised.exception))

    def test_low_battery_asks_to_dock_but_never_interrupts_a_task(self):
        low = dict(pending=False, navigation_active=True, localization_trusted=True, docking_available=True)
        action, reason = server.dock_battery_decision(22.0, **low)
        self.assertEqual("request", action)
        self.assertIn("after the current task", reason)

        # While the task is still running the request just waits.
        self.assertEqual("none", server.dock_battery_decision(22.0, **{**low, "pending": True})[0])
        # Once the robot is idle the queued request goes out.
        self.assertEqual(
            "dock",
            server.dock_battery_decision(22.0, **{**low, "pending": True, "navigation_active": False})[0],
        )
        # Charging back up retires the request.
        self.assertEqual("clear", server.dock_battery_decision(80.0, **{**low, "pending": True})[0])
        self.assertEqual("none", server.dock_battery_decision(80.0, **low)[0])

    def test_critical_battery_docks_only_when_the_robot_knows_where_it_is(self):
        critical = dict(pending=False, navigation_active=True, localization_trusted=True, docking_available=True)
        self.assertEqual("dock", server.dock_battery_decision(8.0, **critical)[0])

        # Lost, or with nowhere to dock, it stops instead of wandering.
        stopped, reason = server.dock_battery_decision(8.0, **{**critical, "localization_trusted": False})
        self.assertEqual("stop", stopped)
        self.assertIn("not localized", reason)
        self.assertEqual("stop", server.dock_battery_decision(8.0, **{**critical, "docking_available": False})[0])
        # An unknown battery must never trigger anything.
        self.assertEqual("none", server.dock_battery_decision(None, **critical)[0])

    def test_dock_request_sends_the_marker_pose_to_the_docking_server(self):
        with map_workspace():
            server.capture_map_profile("Home")
            server.save_navigation_item("Dock", "target", {"x": 1.5, "y": -0.5, "yaw": 3.14}, role="dock")
            with mock.patch.object(server, "navigation_action_available", return_value=True), \
                 mock.patch.object(server, "navigation_preflight"), \
                 mock.patch.object(server, "cancel_navigation_actions") as cancel, \
                 mock.patch("server.subprocess.Popen") as popen:
                popen.return_value = mock.Mock(poll=mock.Mock(return_value=None), pid=4242)
                result = server.dock_command("dock")

        command = popen.call_args.args[0]
        goal = json.loads(command[5])
        self.assertEqual("Dock", result["dock"])
        self.assertEqual("/dock_robot", command[3])
        self.assertEqual("opennav_docking_msgs/action/DockRobot", command[4])
        self.assertFalse(goal["use_dock_id"])
        self.assertEqual(server.DOCK_PLUGIN_NAME, goal["dock_type"])
        self.assertEqual(1.5, goal["dock_pose"]["pose"]["position"]["x"])
        self.assertTrue(goal["navigate_to_staging_pose"])
        # Whatever the robot was driving towards is dropped first.
        cancel.assert_called_once()

    def test_docking_without_a_dock_marker_explains_how_to_set_one(self):
        with map_workspace():
            server.capture_map_profile("Home")
            server.save_navigation_item("Kitchen", "target", {"x": 1, "y": 1, "yaw": 0})
            with self.assertRaises(RuntimeError) as raised:
                server.dock_command("dock")
        self.assertIn("DOCK IS HERE", str(raised.exception))

    def test_navigation_path_and_feedback_are_cached(self):
        class Collector:
            data = {"navigation_path": {"sequence": 2}, "navigation": {}}
            def touch(self): self.touched = True

        collector = Collector()
        path = telemetry.NavigationPath()
        for x, y in ((0.0, 0.0), (1.0, 2.0), (3.0, 4.0)):
            stamped = PoseStamped()
            stamped.pose.position.x = x
            stamped.pose.position.y = y
            path.poses.append(stamped)
        telemetry.TelemetryNode.on_navigation_path(collector, path)
        self.assertEqual([[0.0, 0.0], [1.0, 2.0], [3.0, 4.0]], collector.data["navigation_path"]["points"])
        feedback = telemetry.FollowWaypoints.Impl.FeedbackMessage()
        feedback.feedback.current_waypoint = 2
        telemetry.TelemetryNode.on_waypoint_feedback(collector, feedback)
        self.assertEqual(2, collector.data["navigation"]["current_waypoint"])

    def test_terminal_navigation_status_does_not_stick_forever(self):
        collector = mock.Mock()
        collector.data = {
            "navigation": {
                "available": True, "state": "failed", "label": "NAVIGATION FAILED",
                "action": "goal", "updated": time.time() - 20,
            }
        }
        telemetry.TelemetryNode.refresh_navigation(collector)
        self.assertEqual("idle", collector.data["navigation"]["state"])
        self.assertEqual("READY FOR TARGET", collector.data["navigation"]["label"])

    def test_roboeyes_mood_command_is_recorded(self):
        class Logger:
            def warning(self, _message):
                raise AssertionError("valid mood was rejected")

        class Collector:
            data = {"mood": {"sequence": 2}}

            def touch(self):
                self.touched = True

            def get_logger(self):
                return Logger()

        collector = Collector()
        message = telemetry.String(data="tired")
        telemetry.TelemetryNode.on_mood(collector, message)
        self.assertTrue(collector.touched)
        self.assertEqual(collector.data["mood"]["name"], "tired")
        self.assertEqual(collector.data["mood"]["sequence"], 3)

    def test_ros_warnings_and_tts_are_kept_as_dashboard_events(self):
        class Collector:
            data = {"events": {"sequence": 0, "values": []}, "speech": {}}

            def touch(self):
                self.touched = True

            add_event = telemetry.TelemetryNode.add_event

        collector = Collector()
        telemetry.TelemetryNode.on_speech(collector, telemetry.String(data="Picking up the red cube"))
        warning = telemetry.Log()
        warning.level = 30
        warning.name = "/planner"
        warning.msg = "Path temporarily blocked"
        telemetry.TelemetryNode.on_rosout(collector, warning)
        telemetry.TelemetryNode.on_rosout(collector, warning)
        info = telemetry.Log()
        info.level = 20
        info.name = "/camera"
        info.msg = "frame received"
        telemetry.TelemetryNode.on_rosout(collector, info)
        events = collector.data["events"]["values"]
        self.assertEqual([event["source"] for event in events], ["TTS", "planner"])
        self.assertEqual(events[0]["level"], "speech")
        self.assertEqual(events[1]["level"], "warning")
        self.assertEqual(events[1]["count"], 2)

    def test_info_perception_log_animates_eyes_without_cluttering_messages(self):
        class Collector:
            data = {"events": {"sequence": 0, "values": []}}

            def touch(self):
                self.touched = True

        collector = Collector()
        info = telemetry.Log()
        info.level = 20
        info.name = "/vision"
        info.msg = "Searching for a blue box"
        telemetry.TelemetryNode.on_rosout(collector, info)
        self.assertEqual([], collector.data["events"]["values"])
        self.assertEqual("searching", collector.data["activity"]["state"])
        self.assertTrue(collector.touched)

    def test_activity_classifier_prioritizes_alerts_and_robot_actions(self):
        self.assertEqual(("alert", 6.0), telemetry.classify_activity("Camera fault", "error"))
        self.assertEqual(("gripping", 3.0), telemetry.classify_activity("Picking up the red cube", "speech"))
        self.assertEqual(("found", 3.0), telemetry.classify_activity("Object detected", "info"))
        self.assertEqual(("searching", 3.8), telemetry.classify_activity("Searching for a box", "info"))


class ServerParsingTests(unittest.TestCase):
    def test_standard_restart_stops_before_starting_profile(self):
        responses = [
            mock.Mock(status=200, read=mock.Mock(return_value=b'{"stopped":["mcp"]}')),
            mock.Mock(status=200, read=mock.Mock(return_value=b'{"profile":"standard"}')),
        ]
        connections = []

        def connection_factory(*_args, **_kwargs):
            connection = mock.Mock()
            connection.getresponse.return_value = responses[len(connections)]
            connections.append(connection)
            return connection

        with mock.patch("server.HTTPConnection", side_effect=connection_factory), \
             mock.patch("server.read_text", return_value="token"):
            result = server.restart_standard_profile()
        self.assertTrue(result["ok"])
        self.assertEqual("/v1/stack/stop", connections[0].request.call_args.args[1])
        self.assertEqual("/v1/profiles/standard/start", connections[1].request.call_args.args[1])

    def test_light_selection_is_validated_clamped_and_persisted(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(server, "DASHBOARD_LIGHT_STATE", Path(directory) / "light.json"):
            result = server.set_dashboard_light("bright-white", 160)
            saved = json.loads(server.DASHBOARD_LIGHT_STATE.read_text())
            self.assertEqual(100, result["brightness"])
            self.assertEqual("bright-white", saved["preset"])
            with self.assertRaisesRegex(ValueError, "Unknown light preset"):
                server.set_dashboard_light("ultraviolet", 50)

    def test_child_identity_is_temporary_and_filters_wrong_name(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / "child.json"
            state_path.write_text(json.dumps({
                "name": "Oliver", "expires_at": time.time() + 60,
            }))
            with mock.patch("server.CHILD_IDENTITY_STATE", state_path):
                self.assertEqual("Oliver", server.remembered_child_name())
                for _ in range(20):
                    reaction = server.choose_child_aware_reaction((
                        "Philip, ben jij dat?", "Oliver, leuk dat jij er bent!", "Hallo daar!",
                    ))
                    self.assertNotIn("Philip", reaction)
            state_path.write_text(json.dumps({
                "name": "Oliver", "expires_at": time.time() - 1,
            }))
            with mock.patch("server.CHILD_IDENTITY_STATE", state_path):
                self.assertEqual("", server.remembered_child_name())

    def test_voice_wake_publishes_dashboard_event(self):
        with mock.patch("server.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="published", stderr="")
            self.assertEqual({"ok": True}, server.wake_voice())
        command = run.call_args.args[0]
        self.assertIn("/dashboard_wakeup", command)
        self.assertIn("std_msgs/msg/Bool", command)

    def test_eye_pinch_uses_a_large_dutch_tts_reaction_pool(self):
        self.assertGreaterEqual(len(server.PINCH_REACTIONS), 160)
        self.assertTrue(any("scheet" in reaction.lower() for reaction in server.PINCH_REACTIONS))
        self.assertTrue(any("poep" in reaction.lower() or "drol" in reaction.lower() for reaction in server.PINCH_REACTIONS))
        with tempfile.TemporaryDirectory() as directory:
            request_dir = Path(directory) / "tts-requests"
            with mock.patch("server.DASHBOARD_TTS_REQUEST_DIR", request_dir), \
                 mock.patch("server.time.monotonic", return_value=100.0):
                server.PINCH_LAST_TIME = 0.0
                server.PINCH_LAST_REACTION = -1
                server.PINCH_STREAK = 0
                server.PINCH_STREAK_TIME = 0.0
                result = server.speak_pinch_reaction()
            self.assertIn(result["reaction"], server.PINCH_REACTIONS_GENTLE)
            request_path = next(request_dir.glob("*.json"))
            request = json.loads(request_path.read_text())
            self.assertEqual(result["reaction"], request["text"])
            self.assertTrue(request["replace_pending"])

    def test_angry_wiggle_queues_a_motion_request_atomically(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch("server.DASHBOARD_MOTION_REQUEST_DIR", Path(directory) / "motion-requests"):
            result = server.queue_angry_wiggle()
            request_path = next(server.DASHBOARD_MOTION_REQUEST_DIR.glob("*.json"))
            request = json.loads(request_path.read_text())
        self.assertTrue(result["queued"])
        self.assertEqual("angry-wiggle", request["action"])
        self.assertFalse(request["wait_for_speaking"])

    def test_mouth_pinch_uses_a_large_dutch_tts_reaction_pool(self):
        self.assertGreaterEqual(len(server.MOUTH_REACTIONS), 160)
        self.assertTrue(any("scheet" in reaction.lower() for reaction in server.MOUTH_REACTIONS))
        self.assertTrue(any("poep" in reaction.lower() or "drol" in reaction.lower() for reaction in server.MOUTH_REACTIONS))
        with tempfile.TemporaryDirectory() as directory:
            request_dir = Path(directory) / "tts-requests"
            with mock.patch("server.DASHBOARD_TTS_REQUEST_DIR", request_dir), \
                 mock.patch("server.time.monotonic", return_value=100.0):
                server.MOUTH_PINCH_LAST_TIME = 0.0
                server.MOUTH_PINCH_LAST_REACTION = -1
                server.MOUTH_PINCH_STREAK = 0
                server.MOUTH_PINCH_STREAK_TIME = 0.0
                result = server.speak_mouth_pinch_reaction()
            self.assertIn(result["reaction"], server.MOUTH_REACTIONS_GENTLE)
            request_path = next(request_dir.glob("*.json"))
            request = json.loads(request_path.read_text())
            self.assertEqual(result["reaction"], request["text"])
            self.assertTrue(request["replace_pending"])

    def test_snore_reactions_are_loud_and_varied(self):
        self.assertGreaterEqual(len(server.SNORE_REACTIONS), 5)
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch("server.DASHBOARD_TTS_REQUEST_DIR", Path(directory) / "tts-requests"):
            result = server.face_interaction("snore")
            request_path = next(server.DASHBOARD_TTS_REQUEST_DIR.glob("*.json"))
            request = json.loads(request_path.read_text())
        self.assertIn(result["reaction"], server.SNORE_REACTIONS)
        self.assertEqual("loud", request["style"])

    def test_touch_wake_queues_a_speech_synchronised_stretch(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch("server.DASHBOARD_TTS_REQUEST_DIR", Path(directory) / "tts-requests"), \
             mock.patch("server.DASHBOARD_MOTION_REQUEST_DIR", Path(directory) / "motion-requests"):
            server.face_interaction("wake")
            request_path = next(server.DASHBOARD_MOTION_REQUEST_DIR.glob("*.json"))
            request = json.loads(request_path.read_text())
        self.assertEqual("wake-stretch", request["action"])
        self.assertTrue(request["wait_for_speaking"])

    def test_service_proxy_allows_clean_shutdown_window(self):
        source = (Path(__file__).resolve().parents[1] / "server.py").read_text(encoding="utf-8")
        # The default 30s window covers an ordinary service stop/start; the
        # caller-supplied timeout lets multi-service standby enter/exit calls
        # (see StandbyIdleMonitor and the standby routes) ask for longer.
        self.assertIn("def proxy_service_manager(self, method: str, path: str, body: bytes | None = None, timeout: float = 30) -> None:", source)
        self.assertIn("HTTPConnection(SERVICE_MANAGER_HOST, SERVICE_MANAGER_PORT, timeout=timeout)", source)

    def test_exit_uses_service_manager_to_stop_the_owned_kiosk(self):
        source = (Path(__file__).resolve().parents[1] / "server.py").read_text(encoding="utf-8")
        self.assertIn('"/v1/services/kiosk/stop"', source)
        self.assertIn("Stop the native QML kiosk through its process owner", source)

    def test_ros_summary_uses_fresh_collector_graph_without_cli(self):
        graph = {"ros_graph": {"online": True, "nodes": 4, "updated": time.time()}}
        self.assertEqual(
            {"online": True, "nodes": 4, "domain": "30"},
            server.ros_summary(graph),
        )
        stale = {"ros_graph": {"online": True, "nodes": 4, "updated": time.time() - 30}}
        self.assertEqual(0, server.ros_summary(stale)["nodes"])

    @staticmethod
    def history_payload(timestamp, voltage=12.1):
        return {
            "timestamp": timestamp,
            "system": {
                "cpu_percent": 10,
                "memory": {"percent": 25},
                "jetson_power": {"available": True, "power_w": 7.2},
                "temperature": 48.0,
                "tegrastats": {
                    "available": True, "cpu_percent": 20, "gpu_percent": 30,
                    "temperatures_c": {"cpu": 48.0, "tj": 51.0},
                },
            },
            "telemetry": {"battery": {"available": True, "voltage": voltage, "percent": 75}},
        }

    def test_history_buffer_extracts_metrics_and_prunes_old_samples(self):
        history = server.HistoryBuffer(window_seconds=10)
        history.record(self.history_payload(100, 12.1))
        history.record(self.history_payload(105, 12.0))
        history.record(self.history_payload(121, 11.9))
        result = history.snapshot()
        self.assertEqual(len(result["samples"]), 1)
        self.assertEqual(result["samples"][0]["battery_voltage"], 11.9)
        self.assertEqual(result["samples"][0]["cpu_percent"], 20)
        self.assertEqual(result["samples"][0]["gpu_percent"], 30)
        self.assertEqual(result["samples"][0]["temperature_c"], 51.0)

    def test_sqlite_history_survives_restart_and_compacts_old_rows(self):
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "telemetry.sqlite3"
            now = int(time.time())
            history = server.HistoryBuffer(
                database=database,
                raw_retention_seconds=60,
                summary_retention_seconds=86400,
            )
            history.record(self.history_payload(now - 3600, 12.2))
            history.record(self.history_payload(now, 12.0))

            restarted = server.HistoryBuffer(database=database)
            result = restarted.snapshot()
            self.assertEqual(result["storage"], "sqlite")
            self.assertEqual(len(result["samples"]), 1)
            self.assertEqual(result["samples"][0]["battery_voltage"], 12.0)
            self.assertEqual(result["last_battery"]["voltage"], 12.0)

            with sqlite3.connect(database) as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM telemetry_raw").fetchone()[0], 1)
                hourly = connection.execute(
                    "SELECT battery_voltage, sample_count FROM telemetry_hourly"
                ).fetchone()
            self.assertEqual(hourly, (12.2, 1))

    def test_background_sampler_records_without_status_requests(self):
        recorded = []
        enough_samples = threading.Event()

        class FakeHistory:
            def record(self, payload):
                recorded.append(payload)
                if len(recorded) >= 2:
                    enough_samples.set()

        sampler = server.MeasurementSampler(
            interval=0.02,
            collector=lambda: self.history_payload(int(time.time())),
            history=FakeHistory(),
        )
        sampler.start()
        self.assertTrue(enough_samples.wait(0.5))
        sampler.stop()
        self.assertGreaterEqual(len(recorded), 2)
        self.assertIsNotNone(sampler.snapshot())

    def test_parse_tegrastats_complete_sample(self):
        sample = (
            "RAM 2140/7852MB (lfb 999x4MB) SWAP 12/3926MB "
            "CPU [12%@1400,off,48%@1800,5%@1200,0%@1200,20%@1400] "
            "GR3D_FREQ 37% cpu@48.5C gpu@47.0C tj@49.0C "
            "VDD_CPU_GPU_CV 2100mW/1900mW VDD_SOC 900mW/850mW"
        )
        result = server.parse_tegrastats(sample)
        self.assertTrue(result["available"])
        self.assertEqual(result["ram"], {"used_mb": 2140, "total_mb": 7852})
        self.assertEqual(result["gpu_percent"], 37)
        self.assertEqual(len(result["cpu_cores"]), 6)
        self.assertFalse(result["cpu_cores"][1]["online"])
        self.assertEqual(result["temperatures_c"]["tj"], 49.0)
        self.assertEqual(result["power_rails"]["VDD_SOC"]["average_mw"], 850)

    @mock.patch("server.read_text")
    def test_wireless_quality_is_clamped(self, read_text):
        read_text.return_value = "Inter-| sta\n face | quality\n wlan0: 0000 70.  -42.  -256\n"
        self.assertEqual(server.wireless_quality()["wlan0"], (100, -42.0))

    def test_parse_tegrastats_empty_is_safe(self):
        result = server.parse_tegrastats("")
        self.assertFalse(result["available"])
        self.assertEqual(result["cpu_percent"], 0)
        self.assertEqual(result["cpu_cores"], [])

    @mock.patch("server.interface_ipv4", return_value="192.168.1.24")
    @mock.patch("server.default_interface", return_value="eth0")
    @mock.patch("server.wifi_ssid", return_value=None)
    @mock.patch("server.wireless_quality", return_value={})
    @mock.patch("server.read_text")
    @mock.patch("server.Path")
    def test_network_summary_wired_schema(self, path, read_text, _quality, _ssid, _default, _ipv4):
        eth = mock.Mock(name="eth0")
        eth.name = "eth0"
        net = mock.Mock()
        net.exists.return_value = True
        net.iterdir.return_value = [eth]
        def fake_path(value):
            if value == "/sys/class/net":
                return net
            item = mock.Mock()
            item.exists.return_value = False
            return item
        path.side_effect = fake_path
        read_text.side_effect = lambda value, default="": "1000" if value.endswith("/speed") else "up"
        result = server.network_summary()
        self.assertTrue(result["online"])
        self.assertEqual(result["connection"], "Ethernet")
        self.assertEqual(result["speed_mbps"], 1000)
        self.assertIn("wifi", result)

    @mock.patch.object(server.TEGRASTATS, "snapshot", return_value={"available": False})
    @mock.patch("server.robot_telemetry", return_value={"available": False})
    @mock.patch("server.ros_summary", return_value={"online": True, "nodes": 8, "domain": "30"})
    @mock.patch("server.network_summary", return_value={"online": True, "wifi": {"connected": True}})
    @mock.patch("server.ina3221_power", return_value={"available": True, "power_w": 7.2})
    @mock.patch("server.memory", return_value={"total_gb": 8.0, "used_gb": 2.0, "percent": 25})
    @mock.patch("server.cpu_temperature", return_value=47.0)
    @mock.patch("server.os.getloadavg", return_value=(1.0, 1.0, 1.0))
    @mock.patch("server.shutil.disk_usage")
    def test_status_payload_is_complete(self, disk_usage, *_mocks):
        disk_usage.return_value = mock.Mock(total=1000, used=250, free=750)
        previous = server.SAMPLER.latest
        with mock.patch.object(server.HISTORY, "record") as record:
            server.SAMPLER.latest = server.collect_measurements()
            result = server.status()
        server.SAMPLER.latest = previous
        record.assert_not_called()
        self.assertEqual(result["robot"]["name"], "KruitbosRos")
        self.assertTrue({"temperature", "cpu_percent", "memory", "disk_percent", "uptime_seconds", "jetson_power", "tegrastats"} <= set(result["system"]))
        self.assertTrue({"network", "ros", "telemetry", "timestamp"} <= set(result))


class StandbyActivityTests(unittest.TestCase):
    def setUp(self):
        server.record_activity()

    def test_record_activity_resets_the_idle_clock(self):
        with mock.patch("server.time.monotonic", return_value=100.0):
            server.record_activity()
        with mock.patch("server.time.monotonic", return_value=112.5):
            self.assertAlmostEqual(12.5, server.seconds_since_activity())

    def test_call_service_manager_sends_token_and_parses_json(self):
        response = mock.Mock(status=200, read=mock.Mock(return_value=b'{"standing_by": false}'))
        connection = mock.Mock()
        connection.getresponse.return_value = response
        with mock.patch("server.HTTPConnection", return_value=connection), \
             mock.patch("server.read_text", return_value="secret-token"):
            status_code, payload = server.call_service_manager("GET", "/v1/standby")
        self.assertEqual(200, status_code)
        self.assertEqual({"standing_by": False}, payload)
        self.assertEqual("secret-token", connection.request.call_args.kwargs["headers"]["X-M3-Service-Token"])
        connection.close.assert_called_once()

    def test_idle_monitor_skips_while_already_standing_by(self):
        monitor = server.StandbyIdleMonitor()
        with mock.patch("server.call_service_manager", return_value=(200, {"standing_by": True})) as call, \
             mock.patch("server.record_activity") as record:
            monitor._tick()
        call.assert_called_once_with("GET", "/v1/standby", timeout=8)
        record.assert_called_once()

    def test_idle_monitor_skips_and_resets_clock_while_busy(self):
        monitor = server.StandbyIdleMonitor()
        with mock.patch("server.call_service_manager", return_value=(200, {"standing_by": False, "busy": True})) as call, \
             mock.patch("server.robot_telemetry", return_value={"speech": {"state": "idle"}}), \
             mock.patch("server.record_activity") as record:
            monitor._tick()
        call.assert_called_once_with("GET", "/v1/standby", timeout=8)
        record.assert_called_once()

    def test_idle_monitor_treats_active_speech_as_activity(self):
        monitor = server.StandbyIdleMonitor()
        with mock.patch("server.call_service_manager", return_value=(200, {"standing_by": False, "busy": False})), \
             mock.patch("server.robot_telemetry", return_value={"speech": {"state": "listening"}}), \
             mock.patch("server.seconds_since_activity", return_value=0.0), \
             mock.patch("server.record_activity") as record:
            monitor._tick()
        record.assert_called_once()

    def test_idle_monitor_enters_standby_once_timeout_elapses(self):
        monitor = server.StandbyIdleMonitor()

        def call_service_manager(method, path, *args, **kwargs):
            if path == "/v1/standby":
                return 200, {"standing_by": False, "busy": False}
            if path == "/v1/standby/config":
                return 200, {"idle_timeout_minutes": 10}
            if path == "/v1/standby/enter":
                return 200, {"standing_by": True}
            raise AssertionError(f"unexpected call: {method} {path}")

        with mock.patch("server.call_service_manager", side_effect=call_service_manager) as call, \
             mock.patch("server.robot_telemetry", return_value={"speech": {"state": "idle"}}), \
             mock.patch("server.seconds_since_activity", return_value=10 * 60 + 1), \
             mock.patch("server.record_activity") as record:
            monitor._tick()

        enter_calls = [c for c in call.call_args_list if c.args[1] == "/v1/standby/enter"]
        self.assertEqual(1, len(enter_calls))
        self.assertEqual(b'{"reason":"idle-timeout"}', enter_calls[0].args[2])
        record.assert_called_once()

    def test_idle_monitor_stays_asleep_below_the_configured_timeout(self):
        monitor = server.StandbyIdleMonitor()

        def call_service_manager(method, path, *args, **kwargs):
            if path == "/v1/standby":
                return 200, {"standing_by": False, "busy": False}
            if path == "/v1/standby/config":
                return 200, {"idle_timeout_minutes": 10}
            raise AssertionError(f"unexpected call: {method} {path}")

        with mock.patch("server.call_service_manager", side_effect=call_service_manager) as call, \
             mock.patch("server.robot_telemetry", return_value={"speech": {"state": "idle"}}), \
             mock.patch("server.seconds_since_activity", return_value=10 * 60 - 1), \
             mock.patch("server.record_activity") as record:
            monitor._tick()

        enter_calls = [c for c in call.call_args_list if c.args[1] == "/v1/standby/enter"]
        self.assertEqual(0, len(enter_calls))
        record.assert_not_called()


if __name__ == "__main__":
    unittest.main()

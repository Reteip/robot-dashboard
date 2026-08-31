import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import service_manager


class ServiceCatalogTests(unittest.TestCase):
    def test_manager_clears_only_stale_explore_motion_inhibit(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            inhibit = Path(directory) / "motion-inhibit"
            inhibit.write_text("explore\n")
            with mock.patch.object(service_manager, "MOTION_INHIBIT_FILE", inhibit), \
                 mock.patch.object(manager, "_external_pid", return_value=None):
                self.assertTrue(manager.clear_stale_explore_inhibit())
            self.assertFalse(inhibit.exists())

            inhibit.write_text("maintenance\n")
            with mock.patch.object(service_manager, "MOTION_INHIBIT_FILE", inhibit), \
                 mock.patch.object(manager, "_external_pid", return_value=None):
                self.assertFalse(manager.clear_stale_explore_inhibit())
            self.assertTrue(inhibit.exists())

    def test_manager_preserves_inhibit_while_explore_process_is_active(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            inhibit = Path(directory) / "motion-inhibit"
            inhibit.write_text("explore\n")
            with mock.patch.object(service_manager, "MOTION_INHIBIT_FILE", inhibit), \
                 mock.patch.object(manager, "_external_pid", return_value=1234):
                self.assertFalse(manager.clear_stale_explore_inhibit())
            self.assertTrue(inhibit.exists())

    def test_kiosk_is_native_qml_only(self):
        kiosk = service_manager.CATALOG["kiosk"]
        self.assertIn("qml-kiosk.sh", kiosk.command)
        self.assertEqual("Qt/QML", kiosk.detail["frontend"])
        self.assertNotIn("webkit", kiosk.command.lower())
        self.assertFalse(hasattr(service_manager.ServiceManager, "set_frontend"))

    def test_catalog_covers_startup_and_documented_modes(self):
        required = {
            "controller", "base", "odometry", "robot_model", "arm",
            "mcp", "vision", "arm_intelligence", "asr",
            "openclaw_gateway", "openclaw_bridge", "telemetry",
            "dashboard_api", "kiosk", "audio", "gmapping", "cartographer",
            "slam_toolbox", "rtabmap", "nav2", "cartographer_localization",
            "road_network",
        }
        self.assertTrue(required <= set(service_manager.CATALOG))
        self.assertTrue({"save_map", "save_pose_graph", "save_pbstream"} <= set(service_manager.CATALOG))
        self.assertTrue(all((item.command and item.process_pattern) or item.children for item in service_manager.CATALOG.values()))
        self.assertEqual(("camera", "lidar"), service_manager.CATALOG["base"].children)
        self.assertEqual(("tracker", "pcl_segment", "waste_detect"), service_manager.CATALOG["vision"].children)
        self.assertIn("cartographer_ros", service_manager.REQUIRED_PACKAGES["cartographer"])
        self.assertIn(str(service_manager.MAP_PREFIX), service_manager.CATALOG["save_map"].command)
        self.assertIn("/slam_toolbox/serialize_map", service_manager.CATALOG["save_pose_graph"].command)
        self.assertIn(f"map:={service_manager.MAP_PREFIX}.yaml", service_manager.CATALOG["nav2"].command)
        self.assertIn("use_composition:=False", service_manager.CATALOG["nav2"].command)
        self.assertIn("model_tf", service_manager.CATALOG["nav2"].dependencies)
        # Everyday driving runs the gated house stack, not the vendor launch.
        self.assertIn("house_navigation.launch.py", service_manager.CATALOG["nav2"].command)
        self.assertIn("/localization_gate", service_manager.CATALOG["nav2"].nodes)
        # Docking is an add-on to navigation, not a replacement for it, and
        # stays unavailable until the Nav2 docking server is installed.
        docking = service_manager.CATALOG["docking"]
        self.assertIn("docking.launch.py", docking.command)
        self.assertIn("nav2", docking.dependencies)
        self.assertIn("apriltag", docking.dependencies)
        self.assertIn("camera", docking.dependencies)
        self.assertEqual((), docking.conflicts)
        self.assertTrue(docking.motion_critical)
        self.assertIn("opennav_docking", service_manager.REQUIRED_PACKAGES["docking"])
        # Tag detection costs CPU, so it is switched off again on stop.
        self.assertIn("ControlDetection", docking.stop_command)
        self.assertIn("command: 2", docking.stop_command)
        self.assertIn("/explore/status", service_manager.HEALTH_TOPICS["explore"])
        self.assertIn("/explore/depth_obstacles", service_manager.HEALTH_TOPICS["explore"])
        self.assertIn("/collision_monitor", service_manager.CATALOG["explore"].nodes)
        self.assertIn("/explore_directional_safety_gate", service_manager.CATALOG["explore"].nodes)
        self.assertIn("cartographer_ros", service_manager.REQUIRED_PACKAGES["cartographer_localization"])
        self.assertEqual(
            (str(service_manager.MAP_PREFIX.with_suffix(".yaml")), str(service_manager.MAP_PREFIX.with_suffix(".pgm"))),
            service_manager.REQUIRED_PATHS["nav2"],
        )

    def test_manual_control_interfaces_are_safe_and_exclusive(self):
        self.assertTrue(service_manager.CATALOG["controller"].motion_critical)
        remote = service_manager.CATALOG["remote_control"]
        keyboard = service_manager.CATALOG["keyboard_control"]
        self.assertTrue(remote.motion_critical)
        self.assertTrue(keyboard.motion_critical)
        self.assertIn("keyboard_control", remote.conflicts)
        self.assertIn("remote_control", keyboard.conflicts)
        self.assertIn("manual-control-terminal.sh remote", remote.command)
        self.assertIn("manual-control-terminal.sh keyboard", keyboard.command)
        self.assertEqual(("controller",), remote.dependencies)

    def test_manual_control_start_safely_hands_over_from_other_input(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            process = mock.Mock(pid=1234)

            def status(service_id, *_args):
                return {"state": "external" if service_id == "keyboard_control" else "running" if service_id == "controller" else "stopped"}

            with mock.patch.object(manager, "missing_requirements", return_value=[]), \
                 mock.patch.object(manager, "status", side_effect=status), \
                 mock.patch.object(manager, "stop") as stop, \
                 mock.patch("service_manager.subprocess.Popen", return_value=process):
                manager.start("remote_control")

            stop.assert_called_once_with("keyboard_control")

    def test_clock_jump_reconnects_controller_and_zero_motion_is_burst(self):
        self.assertEqual(0.0, service_manager.ServiceManager._clock_jump(100.0, 50.0, 110.0, 60.0))
        self.assertEqual(12.0, service_manager.ServiceManager._clock_jump(100.0, 50.0, 122.0, 60.0))
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            with mock.patch.object(manager, "status", return_value={"state": "running"}), \
                 mock.patch.object(manager, "stop") as stop, \
                 mock.patch.object(manager, "start") as start:
                manager._recover_controller_clock(12.0)
            stop.assert_called_once_with("controller")
            start.assert_called_once_with("controller")
            with mock.patch.object(service_manager.GRAPH, "publish_zero_motion", return_value=True) as publish:
                manager._safe_zero_motion()
            publish.assert_called_once()

    def test_save_and_stop_explore_always_stops_after_save_attempts(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory) / "state")
            prefix = Path(directory) / "map/latest"
            prefix.parent.mkdir(parents=True)
            prefix.with_suffix(".yaml").write_text("image: latest.pgm\n")
            prefix.with_suffix(".pgm").write_bytes(b"P5\n1 1\n255\n\x00")
            completed = mock.Mock(returncode=0, stdout="success", stderr="")
            telemetry_cache = Path(directory) / "telemetry.json"
            telemetry_cache.write_text(json.dumps({
                "map_pose": {"available": True, "x": 1.0, "y": 2.0, "yaw": 0.3, "updated": time.time()},
                "explore": {"mapped_free_area_m2": 12.5, "goals_reached": 4},
            }))
            checkpoint = prefix.with_suffix(".resume.json")

            def save(command, **_kwargs):
                if "serialize_map" in command[-1]:
                    prefix.with_suffix(".posegraph").write_bytes(b"graph")
                    prefix.with_suffix(".data").write_bytes(b"data")
                return completed

            with mock.patch.object(service_manager, "MAP_PREFIX", prefix), \
                 mock.patch.object(service_manager, "RESUME_CHECKPOINT_FILE", checkpoint), \
                 mock.patch.object(service_manager, "TELEMETRY_CACHE_FILE", telemetry_cache), \
                 mock.patch.object(manager, "status", return_value={"state": "running"}), \
                 mock.patch.object(manager, "stop", return_value={"state": "stopped"}) as stop, \
                 mock.patch("service_manager.subprocess.run", side_effect=save) as run:
                result = manager.save_and_stop_explore()
            self.assertEqual("stopped", result["state"])
            self.assertEqual([], result["errors"])
            self.assertEqual(2, run.call_count)
            saved_checkpoint = json.loads(checkpoint.read_text())
            self.assertEqual({"x": 1.0, "y": 2.0, "yaw": 0.3}, saved_checkpoint["pose"])
            self.assertIn(str(checkpoint), result["saved"])
            stop.assert_called_once_with("explore")

    def test_save_and_stop_explore_stops_when_save_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory) / "state")
            failed = mock.Mock(returncode=1, stdout="", stderr="save failed")
            with mock.patch.object(service_manager, "MAP_PREFIX", Path(directory) / "map/latest"), \
                 mock.patch.object(service_manager, "RESUME_CHECKPOINT_FILE", Path(directory) / "map/latest.resume.json"), \
                 mock.patch.object(service_manager, "TELEMETRY_CACHE_FILE", Path(directory) / "telemetry.json"), \
                 mock.patch.object(manager, "status", return_value={"state": "running"}), \
                 mock.patch.object(manager, "stop", return_value={"state": "stopped"}) as stop, \
                 mock.patch("service_manager.subprocess.run", return_value=failed):
                result = manager.save_and_stop_explore()
            self.assertEqual("stopped", result["state"])
            self.assertTrue(result["errors"])
            stop.assert_called_once_with("explore")

    def test_resume_info_marks_graph_without_pose_checkpoint_as_legacy(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory) / "state")
            prefix = Path(directory) / "map/latest"
            prefix.parent.mkdir(parents=True)
            for suffix in (".posegraph", ".data", ".yaml", ".pgm"):
                prefix.with_suffix(suffix).write_bytes(b"saved")
            with mock.patch.object(service_manager, "MAP_PREFIX", prefix), \
                 mock.patch.object(service_manager, "RESUME_CHECKPOINT_FILE", prefix.with_suffix(".resume.json")):
                info = manager.explore_resume_info()
            self.assertFalse(info["available"])
            self.assertTrue(info["legacy_available"])
            self.assertIn("original map start", info["reason"])

    def test_resume_explore_writes_saved_pose_request_before_start(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory) / "state")
            prefix = Path(directory) / "map/latest"
            prefix.parent.mkdir(parents=True)
            for suffix in (".posegraph", ".data", ".yaml", ".pgm"):
                prefix.with_suffix(suffix).write_bytes(b"saved")
            checkpoint = prefix.with_suffix(".resume.json")
            checkpoint.write_text(json.dumps({
                "pose": {"x": 1.0, "y": 2.0, "yaw": 0.3},
                "mapped_free_area_m2": 12.5,
            }))
            request = Path(directory) / "resume-request.json"
            with mock.patch.object(service_manager, "MAP_PREFIX", prefix), \
                 mock.patch.object(service_manager, "RESUME_CHECKPOINT_FILE", checkpoint), \
                 mock.patch.object(service_manager, "RESUME_REQUEST_FILE", request), \
                 mock.patch.object(manager, "status", return_value={"state": "stopped"}), \
                 mock.patch.object(manager, "ros_nodes", return_value=set()), \
                 mock.patch.object(manager, "process_snapshot", return_value=[]), \
                 mock.patch.object(manager, "start_with_dependencies", return_value={"state": "starting"}):
                result = manager.resume_explore("saved_pose")
            payload = json.loads(request.read_text())
            self.assertEqual(2, payload["match_type"])
            self.assertEqual({"x": 1.0, "y": 2.0, "yaw": 0.3}, payload["pose"])
            self.assertEqual("saved_pose", result["mode"])

    def test_mapping_and_navigation_conflicts_are_symmetric(self):
        exclusive = set(service_manager.MAPPERS + service_manager.LOCALIZERS)
        for service_id in exclusive:
            definition = service_manager.CATALOG[service_id]
            self.assertTrue(exclusive - {service_id} <= set(definition.conflicts))

    def test_explore_start_brings_up_stopped_dependencies_first(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            states = {
                "controller": "stopped",
                "base": "running",
                "odometry": "running",
                "model_tf": "running",
            }

            def status(service_id, *_args):
                return {"state": states.get(service_id, "stopped")}

            def start(service_id):
                states[service_id] = "starting"
                return {"id": service_id, "state": "starting"}

            inhibit = Path(directory) / "motion-inhibit"
            with mock.patch.object(service_manager, "MOTION_INHIBIT_FILE", inhibit), \
                  mock.patch.object(service_manager, "RESUME_REQUEST_FILE", Path(directory) / "resume-request.json"), \
                 mock.patch.object(manager, "status", side_effect=status), \
                 mock.patch.object(manager, "start", side_effect=start) as start_mock:
                result = manager.action("explore", "start")

            self.assertEqual("starting", result["state"])
            self.assertEqual(
                [mock.call("controller"), mock.call("explore")],
                start_mock.call_args_list,
            )
            self.assertTrue(inhibit.is_file())

    def test_explore_start_rejects_unhealthy_dependency(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))

            def status(service_id, *_args):
                return {"state": "degraded" if service_id == "controller" else "running"}

            inhibit = Path(directory) / "motion-inhibit"
            with mock.patch.object(service_manager, "MOTION_INHIBIT_FILE", inhibit), \
                  mock.patch.object(service_manager, "RESUME_REQUEST_FILE", Path(directory) / "resume-request.json"), \
                 mock.patch.object(manager, "status", side_effect=status), \
                 mock.patch.object(manager, "start") as start_mock:
                with self.assertRaisesRegex(RuntimeError, "controller is degraded"):
                    manager.action("explore", "start")
            start_mock.assert_not_called()
            self.assertFalse(inhibit.exists())

    def test_explore_dependency_check_uses_live_ros_nodes(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            inhibit = Path(directory) / "motion-inhibit"
            seen_nodes = []

            def status(service_id, nodes, _processes=None):
                seen_nodes.append((service_id, set(nodes)))
                return {"state": "running" if "/YB_Node" in nodes else "degraded"}

            with mock.patch.object(service_manager, "MOTION_INHIBIT_FILE", inhibit), \
                 mock.patch.object(manager, "ros_nodes", return_value={"/YB_Node"}), \
                 mock.patch.object(manager, "process_snapshot", return_value=[]), \
                 mock.patch.object(manager, "status", side_effect=status), \
                 mock.patch.object(manager, "start", return_value={"state": "starting"}) as start_mock:
                result = manager.start_with_dependencies("explore")

            self.assertEqual("starting", result["state"])
            self.assertTrue(seen_nodes)
            self.assertTrue(all("/YB_Node" in nodes for _, nodes in seen_nodes))
            start_mock.assert_called_once_with("explore")

    def test_status_distinguishes_owned_external_degraded_and_stopped(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            with mock.patch.object(manager, "missing_requirements", return_value=[]):
                with mock.patch.object(manager, "_owned_pid", return_value=123), mock.patch.object(manager, "_external_pid", return_value=None):
                    self.assertEqual(manager.status("controller", {"/YB_Node"})["state"], "running")
                    self.assertEqual(manager.status("controller", set())["state"], "degraded")
                with mock.patch.object(manager, "_owned_pid", return_value=None), mock.patch.object(manager, "_external_pid", return_value=456):
                    self.assertEqual(manager.status("controller", {"/YB_Node"})["state"], "external")
                with mock.patch.object(manager, "_owned_pid", return_value=None), mock.patch.object(manager, "_external_pid", return_value=None):
                    self.assertEqual(manager.status("controller", set())["state"], "stopped")
                    self.assertEqual(manager.status("controller", {"/YB_Node"})["state"], "stopped")

    def test_mcp_status_recognizes_the_installed_multi_brains_api(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            processes = [
                (123, 'bash -lc "python3 -c from multi_brains_pre.mcp_service import main; main()"'),
                (456, "python3 -c from multi_brains_pre.mcp_service import main; main()"),
            ]
            with mock.patch.object(manager, "missing_requirements", return_value=[]):
                result = manager.status("mcp", set(), processes)
            self.assertEqual("external", result["state"])
            self.assertEqual(456, result["pid"])
            self.assertEqual([], result["missing_nodes"])

    def test_mcp_status_recognizes_installed_executable_after_launcher_exits(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            processes = [
                (789, "/usr/bin/python3 /opt/robot/install/multi_brains_pre/lib/multi_brains_pre/mcp_service --ros-args"),
            ]
            with mock.patch.object(manager, "missing_requirements", return_value=[]):
                result = manager.status("mcp", set(), processes)
            self.assertEqual("external", result["state"])
            self.assertEqual(789, result["pid"])

    def test_network_modes_show_both_adapters_and_switch_only_the_requested_profile(self):
        status = mock.Mock(stdout="wlP1p1s0:wifi:connected:Hotspot\nwlx001f05570672:wifi:connected:wifihaar-mt7612u\n", returncode=0)
        switched = mock.Mock(stdout="activated", stderr="", returncode=0)
        with mock.patch("service_manager.subprocess.run", side_effect=[status, switched, status]) as run:
            self.assertEqual(["hotspot", "wifi"], [item["mode"] for item in service_manager.ServiceManager.network_modes()["adapters"]])
            result = service_manager.ServiceManager(Path(tempfile.mkdtemp())).set_network_mode("usb", "wifi")
        self.assertEqual("wifi", result["adapters"][1]["mode"])
        self.assertEqual(["nmcli", "connection", "up", "wifihaar-mt7612u", "ifname", "wlx001f05570672"], run.call_args_list[1].args[0])

    def test_usb_adapter_rejects_hotspot_mode(self):
        with self.assertRaisesRegex(ValueError, "Wi-Fi mode only"):
            service_manager.ServiceManager(Path(tempfile.mkdtemp())).set_network_mode("usb", "hotspot")

    def test_autostart_is_persisted(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            manager = service_manager.ServiceManager(state)
            with mock.patch.object(manager, "status", return_value={"id": "asr"}):
                manager.set_autostart("asr", True)
            self.assertIn("asr", service_manager.ServiceManager(state).autostart)

    def test_log_tail_removes_terminal_color_sequences(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            manager._logfile("controller").write_text("\x1b[35minfo\x1b[0m ready\n", encoding="utf-8")
            self.assertEqual(["info ready"], manager.tail("controller"))

    def test_manager_starts_and_stops_complete_test_process_group(self):
        definition = service_manager.ServiceDefinition(
            "test_sleep", "Test sleep", "test", "test process", "exec sleep 30", "definitely-no-external-test-sleep"
        )
        service_manager.CATALOG[definition.id] = definition
        try:
            with tempfile.TemporaryDirectory() as directory:
                manager = service_manager.ServiceManager(Path(directory))
                started = manager.start(definition.id)
                self.assertTrue(started["owned"])
                self.assertEqual(started["state"], "running")
                stopped = manager.stop(definition.id)
                self.assertEqual(stopped["state"], "stopped")
        finally:
            service_manager.CATALOG.pop(definition.id, None)

    def test_intentionally_stopped_service_is_not_marked_failed(self):
        definition = service_manager.ServiceDefinition(
            "test_expected_stop", "Expected stop", "test", "test process", "exec sleep 30", "no-expected-stop"
        )
        service_manager.CATALOG[definition.id] = definition
        try:
            with tempfile.TemporaryDirectory() as directory:
                manager = service_manager.ServiceManager(Path(directory))
                manager.start(definition.id)
                stopped = manager.stop(definition.id)
                self.assertEqual("stopped", stopped["state"])
                self.assertNotIn(definition.id, manager.failures)
        finally:
            service_manager.CATALOG.pop(definition.id, None)

    def test_motion_stop_publishes_zero_before_and_after_termination(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            events = []

            def terminate(*_args):
                events.append("terminate")
                raise ProcessLookupError

            with mock.patch.object(manager, "_owned_pid", return_value=222), \
                 mock.patch.object(manager, "_safe_zero_motion", side_effect=lambda: events.append("zero")), \
                 mock.patch("service_manager.os.killpg", side_effect=terminate), \
                 mock.patch.object(manager, "status", return_value={"state": "stopped"}):
                manager.stop("arm")
            self.assertEqual(["zero", "terminate", "zero"], events)

    def test_motion_stop_zeroes_even_when_parent_process_is_already_gone(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            with mock.patch.object(manager, "_owned_pid", return_value=None), \
                 mock.patch.object(manager, "_external_pid", return_value=None), \
                 mock.patch.object(manager, "_safe_zero_motion") as zero, \
                 mock.patch.object(manager, "status", return_value={"state": "stopped"}):
                manager.stop("explore")
            zero.assert_called_once()

    def test_bundle_start_and_stop_controls_each_child(self):
        children = (
            service_manager.ServiceDefinition("test_child_a", "A", "test", "child", "exec sleep 30", "no-test-child-a"),
            service_manager.ServiceDefinition("test_child_b", "B", "test", "child", "exec sleep 30", "no-test-child-b"),
        )
        bundle = service_manager.ServiceDefinition("test_bundle", "Bundle", "test", "bundle", children=(children[0].id, children[1].id))
        for definition in (*children, bundle): service_manager.CATALOG[definition.id] = definition
        try:
            with tempfile.TemporaryDirectory() as directory:
                manager = service_manager.ServiceManager(Path(directory))
                self.assertEqual("running", manager.start(bundle.id)["state"])
                self.assertTrue(all(manager.status(child.id, set())["owned"] for child in children))
                self.assertEqual("stopped", manager.stop(bundle.id)["state"])
        finally:
            for definition in (*children, bundle): service_manager.CATALOG.pop(definition.id, None)

    def test_conflicting_mapping_mode_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            def fake_status(service_id, nodes=None, processes=None):
                return {"state": "running" if service_id == "cartographer" else "stopped"}
            with mock.patch.object(manager, "missing_requirements", return_value=[]), \
                 mock.patch.object(manager, "status", side_effect=fake_status):
                with self.assertRaisesRegex(RuntimeError, "cartographer"):
                    manager.start("gmapping")

    def test_nonzero_exit_is_reported_as_failed(self):
        definition = service_manager.ServiceDefinition(
            "test_failure", "Test failure", "test", "failure process", "exit 7", "no-test-failure"
        )
        service_manager.CATALOG[definition.id] = definition
        try:
            with tempfile.TemporaryDirectory() as directory:
                manager = service_manager.ServiceManager(Path(directory))
                manager.start(definition.id)
                manager.processes[definition.id].wait(timeout=2)
                result = manager.status(definition.id, set())
                self.assertEqual("failed", result["state"])
                self.assertIn("code 7", result["diagnosis"])
        finally:
            service_manager.CATALOG.pop(definition.id, None)

    def test_failed_service_can_be_started_again(self):
        definition = service_manager.ServiceDefinition(
            "test_recovery", "Test recovery", "test", "recovery process", "exec sleep 30", "no-test-recovery"
        )
        service_manager.CATALOG[definition.id] = definition
        try:
            with tempfile.TemporaryDirectory() as directory:
                manager = service_manager.ServiceManager(Path(directory))
                manager.failures[definition.id] = 7
                result = manager.start(definition.id)
                self.assertEqual("running", result["state"])
                self.assertNotIn(definition.id, manager.failures)
                manager.stop(definition.id)
        finally:
            service_manager.CATALOG.pop(definition.id, None)

    def test_external_stop_waits_until_process_is_gone(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            with mock.patch.object(manager, "_owned_pid", return_value=None), \
                 mock.patch.object(manager, "_external_pid", return_value=321), \
                 mock.patch("service_manager.os.getpgid", return_value=654), \
                 mock.patch("service_manager.os.killpg") as kill_group, \
                 mock.patch("service_manager.os.kill", side_effect=OSError), \
                 mock.patch.object(manager, "status", return_value={"state": "stopped"}):
                result = manager.stop("telemetry")
            self.assertEqual("stopped", result["state"])
            kill_group.assert_called_once_with(654, service_manager.signal.SIGTERM)

    def test_snapshot_uses_primary_services_as_health_denominator(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            with mock.patch.object(manager, "ros_nodes", return_value=set()), \
                 mock.patch.object(manager, "process_snapshot", return_value=[]):
                result = manager.snapshot()
            self.assertEqual(len(service_manager.PRIMARY_SERVICES), result["total"])
            self.assertNotIn("command", result["services"][0])
            self.assertNotIn("process_pattern", result["services"][0])

    def test_snapshot_only_alarms_for_active_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            def status(service_id, _nodes, _processes):
                state = "external" if service_id == "controller" else "unavailable" if service_id == "rtabmap" else "stopped"
                return {"id": service_id, "state": state}
            with mock.patch.object(manager, "ros_nodes", return_value=set()), \
                 mock.patch.object(manager, "process_snapshot", return_value=[]), \
                 mock.patch.object(manager, "status", side_effect=status):
                self.assertEqual("running", manager.snapshot()["state"])

            def failed_status(service_id, _nodes, _processes):
                return {"id": service_id, "state": "failed" if service_id == "base" else "stopped"}
            with mock.patch.object(manager, "ros_nodes", return_value=set()), \
                 mock.patch.object(manager, "process_snapshot", return_value=[]), \
                 mock.patch.object(manager, "status", side_effect=failed_status):
                self.assertEqual("degraded", manager.snapshot()["state"])

    def test_missing_runtime_is_unavailable_and_cannot_start(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            with mock.patch.object(manager, "missing_requirements", return_value=["ROS package rtabmap_launch"]), \
                 mock.patch.object(manager, "_owned_pid", return_value=None), \
                 mock.patch.object(manager, "_external_pid", return_value=None):
                result = manager.status("rtabmap", set())
                self.assertEqual("unavailable", result["state"])
                self.assertFalse(result["available"])
                with self.assertRaisesRegex(RuntimeError, "rtabmap_launch"):
                    manager.start("rtabmap")

    def test_asr_command_provides_its_native_library_path(self):
        command = service_manager.CATALOG["asr"].command
        self.assertIn(str(service_manager.ASR_LIB_DIR), command)
        self.assertIn("LD_LIBRARY_PATH", command)

    def test_manager_unit_prevents_privilege_escalation(self):
        unit = (Path(__file__).resolve().parents[1] / "robot-service-manager.service").read_text(encoding="utf-8")
        self.assertIn("NoNewPrivileges=yes", unit)
        self.assertIn("UMask=0077", unit)
        self.assertIn("EnvironmentFile=-%h/.config/m3pro-dashboard.env", unit)
        self.assertNotIn("/home/jetson", unit)

    def test_installation_files_are_user_portable(self):
        root = Path(__file__).resolve().parents[1]
        portable_files = (
            "install-dashboard.sh", "verify-installation.sh", "run-service-manager.sh",
            "launch-dashboard.sh", "qml-kiosk.sh", "qml-eyes.sh",
            "manual-control-terminal.sh", "robot-service-manager.service",
        )
        for name in portable_files:
            self.assertNotIn("/home/jetson", (root / name).read_text(encoding="utf-8"), name)
        installer = (root / "install-dashboard.sh").read_text(encoding="utf-8")
        self.assertIn("M3_MAP_OUTPUT", installer)
        self.assertIn("nav2_map_server", installer)
        self.assertIn("systemctl --user enable --now robot-service-manager.service", installer)


class StandbyTests(unittest.TestCase):
    def setUp(self):
        # Safety net: this project's tests run on the real robot's Python
        # environment, and /dev/myserial is the real, shared hardware serial
        # link to the physical controller (not something the test sandbox
        # isolates). A prior version of this suite let an unmocked
        # enter_standby/exit_standby call open that real device and briefly
        # corrupt the live micro_ros_agent's connection, crashing the actual
        # robot's controller service. Every test in this class must mock
        # set_arm_torque (or serial.Serial) explicitly; this guard makes any
        # test that forgets fail loudly instead of touching real hardware.
        guard = mock.patch("serial.Serial", side_effect=AssertionError(
            "Test attempted to open the real serial device - mock set_arm_torque or serial.Serial explicitly."
        ))
        guard.start()
        self.addCleanup(guard.stop)

    def test_config_defaults_and_validates_range(self):
        with tempfile.TemporaryDirectory() as directory:
            config_file = Path(directory) / "standby-config.json"
            with mock.patch.object(service_manager, "STANDBY_CONFIG_FILE", config_file):
                self.assertEqual({"idle_timeout_minutes": 15}, service_manager.get_standby_config())
                self.assertEqual({"idle_timeout_minutes": 30}, service_manager.set_standby_config(30))
                self.assertEqual({"idle_timeout_minutes": 30}, service_manager.get_standby_config())
                self.assertEqual({"idle_timeout_minutes": 180}, service_manager.set_standby_config(999))
                self.assertEqual({"idle_timeout_minutes": 1}, service_manager.set_standby_config(-5))
                with self.assertRaises(ValueError):
                    service_manager.set_standby_config("not-a-number")

    def test_standby_busy_reflects_active_task_groups(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))

            def status(service_id, *_args):
                return {"state": "running" if service_id == "nav2" else "stopped"}

            with mock.patch.object(manager, "ros_nodes", return_value=set()), \
                 mock.patch.object(manager, "process_snapshot", return_value=[]), \
                 mock.patch.object(manager, "status", side_effect=status):
                self.assertTrue(manager.standby_busy())

            with mock.patch.object(manager, "ros_nodes", return_value=set()), \
                 mock.patch.object(manager, "process_snapshot", return_value=[]), \
                 mock.patch.object(manager, "status", return_value={"state": "stopped"}):
                self.assertFalse(manager.standby_busy())

    def test_enter_standby_snapshots_and_stops_running_non_keep_alive_services(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory) / "state")
            snapshot_file = Path(directory) / "standby-snapshot.json"

            def status(service_id, *_args):
                return {"state": "running" if service_id in ("camera", "lidar", "arm") else "stopped"}

            with mock.patch.object(service_manager, "STANDBY_SNAPSHOT_FILE", snapshot_file), \
                 mock.patch.object(manager, "ros_nodes", return_value=set()), \
                 mock.patch.object(manager, "process_snapshot", return_value=[]), \
                 mock.patch.object(manager, "status", side_effect=status), \
                 mock.patch.object(manager, "stop", side_effect=lambda sid: {"id": sid, "state": "stopped"}) as stop:
                result = manager.enter_standby("manual")

            self.assertEqual({"camera", "lidar", "arm"}, set(result["restore"]))
            self.assertEqual({"camera", "lidar", "arm"}, {call.args[0] for call in stop.call_args_list})
            saved = json.loads(snapshot_file.read_text(encoding="utf-8"))
            self.assertEqual({"camera", "lidar", "arm"}, set(saved["services"]))
            self.assertEqual("manual", saved["reason"])
            # controller/asr/dashboard_api/etc. are never captured or stopped.
            for keep_alive in service_manager.STANDBY_KEEP_ALIVE:
                self.assertNotIn(keep_alive, result["restore"])

    def test_enter_standby_rejects_double_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory) / "state")
            snapshot_file = Path(directory) / "standby-snapshot.json"
            snapshot_file.write_text(json.dumps({"reason": "manual", "entered_at": 0, "services": []}), encoding="utf-8")
            with mock.patch.object(service_manager, "STANDBY_SNAPSHOT_FILE", snapshot_file):
                with self.assertRaises(RuntimeError):
                    manager.enter_standby("manual")

    def test_enter_standby_gracefully_saves_and_stops_active_explore(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory) / "state")
            snapshot_file = Path(directory) / "standby-snapshot.json"

            def status(service_id, *_args):
                return {"state": "running" if service_id == "explore" else "stopped"}

            with mock.patch.object(service_manager, "STANDBY_SNAPSHOT_FILE", snapshot_file), \
                 mock.patch.object(manager, "ros_nodes", return_value=set()), \
                 mock.patch.object(manager, "process_snapshot", return_value=[]), \
                 mock.patch.object(manager, "status", side_effect=status), \
                 mock.patch.object(manager, "save_and_stop_explore", return_value={"state": "stopped"}) as save_stop, \
                 mock.patch.object(manager, "stop") as stop:
                result = manager.enter_standby("manual")

            save_stop.assert_called_once()
            stop.assert_not_called()
            self.assertIn("explore", result["restore"])

    def test_exit_standby_restores_previous_services_in_dependency_order(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory) / "state")
            snapshot_file = Path(directory) / "standby-snapshot.json"
            snapshot_file.write_text(json.dumps({
                "reason": "manual", "entered_at": time.time(), "services": ["arm", "camera", "lidar"],
            }), encoding="utf-8")
            started_order = []
            with mock.patch.object(service_manager, "STANDBY_SNAPSHOT_FILE", snapshot_file), \
                 mock.patch.object(manager, "start", side_effect=lambda sid: started_order.append(sid) or {"id": sid, "state": "running"}):
                result = manager.exit_standby()

            self.assertFalse(snapshot_file.exists())
            self.assertEqual(["camera", "lidar", "arm"], started_order)
            self.assertEqual(["camera", "lidar", "arm"], result["restored"])

    def test_exit_standby_resumes_explore_from_saved_pose_when_available(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory) / "state")
            snapshot_file = Path(directory) / "standby-snapshot.json"
            snapshot_file.write_text(json.dumps({
                "reason": "manual", "entered_at": time.time(), "services": ["explore"],
            }), encoding="utf-8")
            with mock.patch.object(service_manager, "STANDBY_SNAPSHOT_FILE", snapshot_file), \
                 mock.patch.object(manager, "explore_resume_info", return_value={"available": True}), \
                 mock.patch.object(manager, "resume_explore") as resume_explore, \
                 mock.patch.object(manager, "start_with_dependencies") as start_with_dependencies:
                result = manager.exit_standby()

            resume_explore.assert_called_once_with("saved_pose")
            start_with_dependencies.assert_not_called()
            self.assertIn("explore", result["restored"])

    def test_exit_standby_is_a_no_op_when_already_awake(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory) / "state")
            snapshot_file = Path(directory) / "standby-snapshot.json"
            with mock.patch.object(service_manager, "STANDBY_SNAPSHOT_FILE", snapshot_file):
                result = manager.exit_standby()
            self.assertEqual({"standing_by": False, "already_awake": True}, result)


class ArmTorqueTests(unittest.TestCase):
    def setUp(self):
        # Same safety net as StandbyTests.setUp - see that docstring for why
        # this matters. Tests here that intentionally exercise the real
        # serial call path replace sys.modules["serial"] entirely, which
        # takes precedence over this guard for their duration.
        guard = mock.patch("serial.Serial", side_effect=AssertionError(
            "Test attempted to open the real serial device - mock set_arm_torque or serial.Serial explicitly."
        ))
        guard.start()
        self.addCleanup(guard.stop)

    def test_arm_torque_frame_matches_the_vendor_serial_protocol(self):
        # Bytes independently derived from ~/config_robot.py's
        # MicroROS_Robot.set_arm_torque/__send framing (HEAD=0xFF,
        # DEVICE_ID=0xFC, ORDER=0x22, checksum over COMPLEMENT + value).
        self.assertEqual(bytes([0xFF, 0xFC, 0x04, 0x22, 0x00, 0x26]), service_manager.arm_torque_frame(False))
        self.assertEqual(bytes([0xFF, 0xFC, 0x04, 0x22, 0x01, 0x27]), service_manager.arm_torque_frame(True))

    def test_set_arm_torque_writes_frame_and_restarts_a_running_controller(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            connection = mock.MagicMock()
            connection.__enter__.return_value = connection
            serial_module = mock.MagicMock()
            serial_module.Serial.return_value = connection
            serial_module.SerialException = Exception

            with mock.patch.object(manager, "status", return_value={"state": "running"}), \
                 mock.patch.object(manager, "stop") as stop, \
                 mock.patch.object(manager, "start") as start, \
                 mock.patch.dict("sys.modules", {"serial": serial_module}), \
                 mock.patch("service_manager.time.sleep"):
                result = manager.set_arm_torque(False)

            stop.assert_called_once_with("controller")
            start.assert_called_once_with("controller")
            serial_module.Serial.assert_called_once_with(str(service_manager.ARM_SERIAL_DEVICE), 2000000, timeout=0.2)
            connection.write.assert_called_once_with(service_manager.arm_torque_frame(False))
            connection.flush.assert_called_once()
            self.assertEqual({"ok": True, "torque_enabled": False, "controller_restarted": True}, result)

    def test_set_arm_torque_leaves_a_stopped_controller_stopped(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            connection = mock.MagicMock()
            connection.__enter__.return_value = connection
            serial_module = mock.MagicMock()
            serial_module.Serial.return_value = connection
            serial_module.SerialException = Exception

            with mock.patch.object(manager, "status", return_value={"state": "stopped"}), \
                 mock.patch.object(manager, "stop") as stop, \
                 mock.patch.object(manager, "start") as start, \
                 mock.patch.dict("sys.modules", {"serial": serial_module}), \
                 mock.patch("service_manager.time.sleep"):
                result = manager.set_arm_torque(True)

            stop.assert_not_called()
            start.assert_not_called()
            self.assertEqual({"ok": True, "torque_enabled": True, "controller_restarted": False}, result)

    def test_set_arm_torque_restarts_controller_even_when_the_write_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            serial_module = mock.MagicMock()
            serial_module.Serial.side_effect = OSError("device unavailable")
            serial_module.SerialException = Exception

            with mock.patch.object(manager, "status", return_value={"state": "running"}), \
                 mock.patch.object(manager, "stop") as stop, \
                 mock.patch.object(manager, "start") as start, \
                 mock.patch.dict("sys.modules", {"serial": serial_module}), \
                 mock.patch("service_manager.time.sleep"):
                with self.assertRaisesRegex(RuntimeError, "Arm torque command failed"):
                    manager.set_arm_torque(False)

            stop.assert_called_once_with("controller")
            start.assert_called_once_with("controller")

    def test_enter_standby_and_exit_standby_never_call_set_arm_torque(self):
        # Live diagnosis on the real robot proved the currently-flashed
        # controller firmware no longer implements the legacy raw command
        # protocol set_arm_torque relies on (reading back the firmware
        # version - the vendor's own read command - never gets a reply in
        # that format; the serial link only carries micro-ROS/XRCE-DDS
        # session traffic). Calling it from standby would only add a
        # needless controller stop/restart cycle for zero real effect, so
        # it must stay unwired until firmware support is confirmed again.
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory) / "state")
            enter_snapshot = Path(directory) / "standby-snapshot.json"

            with mock.patch.object(service_manager, "STANDBY_SNAPSHOT_FILE", enter_snapshot), \
                 mock.patch.object(manager, "ros_nodes", return_value=set()), \
                 mock.patch.object(manager, "process_snapshot", return_value=[]), \
                 mock.patch.object(manager, "status", return_value={"state": "stopped"}), \
                 mock.patch.object(manager, "set_arm_torque") as set_arm_torque:
                manager.enter_standby("manual")
                set_arm_torque.assert_not_called()

            exit_snapshot = Path(directory) / "standby-snapshot.json"
            exit_snapshot.write_text(json.dumps({
                "reason": "manual", "entered_at": time.time(), "services": ["arm"],
            }), encoding="utf-8")
            with mock.patch.object(service_manager, "STANDBY_SNAPSHOT_FILE", exit_snapshot), \
                 mock.patch.object(manager, "start", return_value={"id": "arm", "state": "running"}), \
                 mock.patch.object(manager, "set_arm_torque") as set_arm_torque:
                manager.exit_standby()
                set_arm_torque.assert_not_called()


if __name__ == "__main__":
    unittest.main()

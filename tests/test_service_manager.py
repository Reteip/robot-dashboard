import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import service_manager


class ServiceCatalogTests(unittest.TestCase):
    def test_frontend_selector_persists_qml_and_keeps_webkit_as_default(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            with mock.patch.object(service_manager, "FRONTEND_FILE", state / "frontend.json"), \
                 mock.patch.object(service_manager, "CATALOG", dict(service_manager.CATALOG)):
                manager = service_manager.ServiceManager(state)
                self.assertEqual("web", manager.frontend()["selected"])
                with mock.patch.object(manager, "status", return_value={"state": "stopped"}):
                    result = manager.set_frontend("qml")
                self.assertEqual("qml", result["selected"])
                self.assertEqual("Qt/QML", service_manager.CATALOG["kiosk"].detail["frontend"])
                self.assertEqual("qml", json.loads((state / "frontend.json").read_text())["frontend"])

    def test_qml_recovery_switches_to_webkit_only_after_a_failed_kiosk(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            frontend_file = state / "frontend.json"
            frontend_file.write_text('{"frontend": "qml"}\n')
            with mock.patch.object(service_manager, "FRONTEND_FILE", frontend_file), \
                 mock.patch.object(service_manager, "CATALOG", dict(service_manager.CATALOG)), \
                 mock.patch("service_manager.time.sleep"), \
                 mock.patch.object(service_manager.ServiceManager, "status", return_value={"state": "failed"}), \
                 mock.patch.object(service_manager.ServiceManager, "start") as start:
                manager = service_manager.ServiceManager(state)
                manager._recover_qml_kiosk()
                self.assertEqual("web", json.loads(frontend_file.read_text())["frontend"])
                self.assertEqual("WebKit", service_manager.CATALOG["kiosk"].detail["frontend"])
                start.assert_called_once_with("kiosk")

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

    def test_mapping_and_navigation_conflicts_are_symmetric(self):
        exclusive = set(service_manager.MAPPERS + service_manager.LOCALIZERS)
        for service_id in exclusive:
            definition = service_manager.CATALOG[service_id]
            self.assertEqual(exclusive - {service_id}, set(definition.conflicts))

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

    def test_motion_stop_publishes_zero_before_termination(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = service_manager.ServiceManager(Path(directory))
            with mock.patch.object(manager, "_owned_pid", side_effect=[222, None]), \
                 mock.patch.object(manager, "_safe_zero_motion") as zero, \
                 mock.patch("service_manager.os.killpg", side_effect=ProcessLookupError), \
                 mock.patch.object(manager, "status", return_value={"state": "stopped"}):
                manager.stop("arm")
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
                 mock.patch("service_manager.subprocess.run"), \
                 mock.patch("service_manager.os.kill", side_effect=OSError), \
                 mock.patch.object(manager, "status", return_value={"state": "stopped"}):
                result = manager.stop("telemetry")
            self.assertEqual("stopped", result["state"])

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
        self.assertIn("/home/jetson/software/vioce_toolbox_lib", command)
        self.assertIn("LD_LIBRARY_PATH", command)


if __name__ == "__main__":
    unittest.main()

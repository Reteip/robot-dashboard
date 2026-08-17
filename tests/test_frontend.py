import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
QML = ROOT / "qml"


class NativeFrontendContractTests(unittest.TestCase):
    def source(self, name: str) -> str:
        return (QML / name).read_text(encoding="utf-8")

    def test_native_qml_is_the_only_frontend(self):
        manager = (ROOT / "service_manager.py").read_text(encoding="utf-8")
        server = (ROOT / "server.py").read_text(encoding="utf-8")
        installer = (ROOT / "install-dashboard.sh").read_text(encoding="utf-8")
        for obsolete in (
            "index.html", "app.js", "kiosk.py", "styles.css", "eyes.css",
            "services.css", "status.css", "run-background-collector.sh",
            "robot-dashboard-collector.service",
        ):
            self.assertFalse((ROOT / obsolete).exists(), obsolete)
        self.assertNotIn("WebKit", manager)
        self.assertNotIn("/api/frontend", server)
        self.assertIn("qml-kiosk.sh", manager)
        self.assertIn('rm -f "${HOME}/.config/systemd/user/robot-dashboard-collector.service"', installer)

    def test_main_exposes_three_touch_views_and_live_api(self):
        main = self.source("Main.qml")
        self.assertIn("StackLayout", main)
        self.assertIn("EyesFace", main)
        self.assertIn("StatusView", main)
        self.assertIn("ServicesView", main)
        self.assertIn('sequence: "F1"', main)
        self.assertIn('sequence: "F2"', main)
        self.assertIn('sequence: "F3"', main)
        self.assertIn('request("/api/history"', main)
        self.assertIn('request("/api/eyes/open"', main)
        self.assertIn("Component.onCompleted: {\n        // Start in the same GPU-rendered Eyes mode", main)
        self.assertIn("// control. The API call is idempotent when the overlay is already up.\n        openShaderEyes()", main)
        self.assertIn("/api/services", main)
        self.assertIn("/api/exit", main)
        self.assertNotIn("ShaderEffect", main)

    def test_services_keep_manual_controls_visible_and_network_modes_out(self):
        services = self.source("ServicesView.qml")
        self.assertIn('manualControlIds: ["remote_control", "keyboard_control"]', services)
        self.assertIn("MANUAL CONTROL", services)
        self.assertIn("START GAMEPAD", services)
        self.assertIn("OPEN KEYBOARD", services)
        self.assertIn("STOP & ZERO", services)
        self.assertNotIn("NETWORK MODES", services)
        self.assertNotIn("networkModeRequested", services)

    def test_mapping_and_navigation_controls_are_native(self):
        main = self.source("Main.qml")
        services = self.source("ServicesView.qml")
        map_view = self.source("MapView.qml")
        self.assertIn('root.openMode("MAPPING"', services)
        self.assertIn('root.openMode("NAVIGATION"', services)
        self.assertIn("MapView", main)
        self.assertIn("function saveMap()", main)
        self.assertIn("function sendNavigationPoint", main)
        self.assertIn('api/map.png?v=', map_view)
        self.assertIn("SET START", map_view)
        self.assertIn("SEND GOAL", map_view)
        self.assertIn("ADD WAYPOINT", map_view)
        self.assertIn("RUN ROUTE", map_view)
        self.assertIn("UNDO", map_view)
        self.assertIn("CLEAR", map_view)
        self.assertIn("CANCEL", map_view)
        self.assertIn("function runWaypoints", main)
        self.assertIn('request("/api/navigation/waypoints"', main)
        self.assertIn('request("/api/navigation/library/save"', main)
        self.assertIn("SAVE TARGET", map_view)
        self.assertIn("SAVE ROUTE", map_view)
        self.assertIn("navigationPath", map_view)
        self.assertIn("navigationLocalPath", map_view)
        self.assertIn("robotPose", map_view)
        self.assertIn("LOCALIZED", map_view)
        self.assertIn("onReleased", map_view)

    def test_status_and_digital_twin_use_live_telemetry(self):
        status = self.source("StatusView.qml")
        twin = self.source("DigitalTwin.qml")
        self.assertIn("DigitalTwin", status)
        self.assertIn('jointValues: root.value("telemetry.joints.values"', status)
        self.assertIn('endEffector: root.value("telemetry.end_effector"', status)
        self.assertIn('motion: root.value("telemetry.motion"', status)
        self.assertIn('"system.memory.percent"', status)
        self.assertIn('"system.disk_free_gb"', status)
        self.assertIn("m3pro.urdf", twin)
        self.assertNotIn("ShaderEffect", twin)

    def test_qml_assets_and_module_manifest_exist(self):
        qmldir = (QML / "qmldir").read_text(encoding="utf-8")
        self.assertIn("MapView 1.0 MapView.qml", qmldir)
        for component in (
            "ConsolePanel", "DigitalTwin", "EyesFace", "HistoryChart",
            "MapView", "Metric", "ServiceRow", "ServicesView", "StatusView",
        ):
            self.assertTrue((QML / f"{component}.qml").is_file(), component)
        for asset in (
            "crt-reference-overlay.png", "crt-screen-texture.png",
            "crt-button-power-awake.png", "crt-button-status-unpressed.png",
        ):
            path = ROOT / "assets" / asset
            self.assertTrue(path.is_file(), asset)
            self.assertEqual(b"\x89PNG\r\n\x1a\n", path.read_bytes()[:8], asset)

    def test_hiccups_can_be_started_by_holding_the_nose(self):
        eyes = self.source("ShaderEyes.qml")
        self.assertIn("onPressAndHold: { held = true; if (!eyes.markInteraction()) eyes.startHiccups() }", eyes)
        self.assertIn('eyes.post("/api/face/hiccup-jolt")', eyes)
        self.assertIn("Timer { id: hiccupAutoStop; interval: 20000", eyes)
        self.assertIn("eyes.shaderTime - eyes.lastInteractionAt <= 80", eyes)
        self.assertIn('if (voiceState === "listening")', eyes)

    def test_snoring_is_bounded_and_requires_stationary_inactivity(self):
        eyes = self.source("ShaderEyes.qml")
        self.assertIn("shaderTime - lastInteractionAt < 120", eyes)
        self.assertIn("property real lastInteractionAt: 0", eyes)
        self.assertIn("Math.abs(linearSpeed) > .015", eyes)
        self.assertIn("navigationActive", eyes)
        self.assertIn("snoredSinceInteraction", eyes)
        self.assertIn("Timer { id: snoreEnd; interval: 30000; onTriggered: eyes.finishSnoring() }", eyes)
        self.assertIn('eyes.post("/api/face/snore")', eyes)
        self.assertIn("powerPressed = true", eyes)
        self.assertIn('post("/api/face/wake")', eyes)
        self.assertIn('post("/api/face/wake-motion")', eyes)


if __name__ == "__main__":
    unittest.main()

import json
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

    def test_standard_start_has_immediate_touch_feedback(self):
        main = self.source("Main.qml")
        services = self.source("ServicesView.qml")
        self.assertIn("property bool standardStartBusy: false", main)
        self.assertIn("function startStandard()", main)
        self.assertIn('standardBusyAction = action === "restart"', main)
        self.assertIn('"Standard robot services " + (action === "restart" ? "restarted" : "started")', main)
        self.assertIn("standardStartBusy: app.standardStartBusy", main)
        self.assertIn('"↻  RESTART STANDARD"', services)
        self.assertIn('"▶  START STANDARD"', services)
        self.assertIn('onClicked: root.standardActive() ? root.restartStandard() : root.startStandard()', services)
        self.assertIn('text: "■  STOP STACK"', services)
        self.assertIn('function standardStackAction(action)', main)
        self.assertIn('/api/service-profiles/standard/', main)
        self.assertIn("scale: down ? 0.96 : 1", services)
        self.assertIn("BusyIndicator", services)

    def test_rgb_light_controller_has_voice_aware_presets(self):
        main = self.source("Main.qml")
        services = self.source("ServicesView.qml")
        lights = self.source("LightDialog.qml")
        telemetry_source = (ROOT / "telemetry.py").read_text(encoding="utf-8")
        self.assertIn('text: "☀  LIGHTS"', services)
        self.assertIn('request("/api/lights"', main)
        self.assertIn('"bright-white", "BRIGHT WHITE"', lights)
        self.assertIn('"warm-white", "WARM WHITE"', lights)
        self.assertIn('"flow", "BLUE FLOW"', lights)
        self.assertIn("BRIGHTNESS", lights)
        self.assertIn('create_publisher(ColorRGBA, "/rgb"', telemetry_source)
        self.assertIn('voice_busy', telemetry_source)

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
        self.assertIn("PICK TARGET", map_view)
        self.assertIn("GO TO TARGET", map_view)
        self.assertIn("ADD STOP", map_view)
        self.assertIn("RUN ROUTE", map_view)
        self.assertIn("UNDO", map_view)
        self.assertIn("CLEAR", map_view)
        self.assertIn("CANCEL", map_view)
        self.assertIn("function runWaypoints", main)
        self.assertIn('request("/api/navigation/waypoints"', main)
        self.assertIn('request("/api/navigation/library/save"', main)
        self.assertIn("SAVE PLACE", map_view)
        self.assertIn("SAVE ROUTE", map_view)
        self.assertIn("navigationPath", map_view)
        self.assertIn("navigationLocalPath", map_view)
        self.assertIn("robotPose", map_view)
        self.assertIn("LOCALIZED", map_view)
        self.assertIn("onReleased", map_view)

    def test_house_maps_are_managed_from_the_map_popups(self):
        main = self.source("Main.qml")
        panel = self.source("MapProfilePanel.qml")
        qmldir = self.source("qmldir")
        self.assertIn("MapProfilePanel 1.0 MapProfilePanel.qml", qmldir)
        self.assertIn("MapProfilePanel {", main)
        self.assertIn('request("/api/map/profiles"', main)
        self.assertIn('request("/api/map/profiles/" + command', main)
        for command in ("capture", "activate", "default", "delete"):
            self.assertIn(f'mapProfileAction("{command}"', main)
        # Deleting a map also forgets its markers, so it takes two presses.
        self.assertIn("mapProfileConfirmId !== id", main)
        # Re-capturing keeps the profile ID, which is what keeps markers bound.
        self.assertIn("+ SAVE AS NEW", panel)
        self.assertIn("↻ UPDATE MAP", panel)
        self.assertIn("★ SET DEFAULT", panel)
        self.assertIn("held_by", panel)
        self.assertIn("The live map belongs to no profile yet", panel)

    def test_dock_marker_is_captured_from_the_robot_pose(self):
        main = self.source("Main.qml")
        map_view = self.source("MapView.qml")
        self.assertIn("⌁ DOCK IS HERE", map_view)
        self.assertIn("signal saveRequested(string kind, string name, string role, bool atRobot)", map_view)
        self.assertIn('root.saveRequested("target", itemName.text || "Dock", "dock", true)', map_view)
        self.assertIn('"DOCK · "', map_view)
        self.assertIn("function saveNavigationItem(kind, name, role, atRobot)", main)
        self.assertIn('value("telemetry.map_pose", ({}))', main)
        self.assertIn("Robot position unknown · localize before capturing the dock", main)

    def test_every_component_imports_the_way_this_runtime_needs(self):
        # The kiosk runs Qt 5 qmlscene, which rejects versionless imports with
        # "Library import requires a version" and refuses to load the file.
        # qmllint here is Qt 6 and accepts both, so it cannot catch this.
        for path in sorted(QML.glob("*.qml")):
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.startswith("import "):
                    continue
                parts = line.split()
                self.assertRegex(
                    parts[-1], r"^\d+\.\d+$",
                    f"{path.name}: '{line.strip()}' needs an explicit version for Qt 5",
                )

    def test_dock_controls_report_readiness_before_offering_to_drive(self):
        main = self.source("Main.qml")
        map_view = self.source("MapView.qml")
        self.assertIn("⌁ GO DOCK", map_view)
        self.assertIn("↥ UNDOCK", map_view)
        # Both buttons stay disabled until a dock exists and its server runs.
        self.assertIn("!!root.dockStatus.dock_set && !!root.dockStatus.server_ready", map_view)
        self.assertIn("No dock set for this map · park in the dock and press DOCK IS HERE", map_view)
        self.assertIn("RETURN QUEUED", map_view)
        self.assertIn('request("/api/dock"', main)
        self.assertIn('request("/api/navigation/" + action', main)
        self.assertIn("onDockRequested: app.dockRobot(\"dock\")", main)
        self.assertIn("onUndockRequested: app.dockRobot(\"undock\")", main)

    def test_navigation_badge_reports_amcl_confidence(self):
        main = self.source("Main.qml")
        map_view = self.source("MapView.qml")
        self.assertIn('localization: app.value("telemetry.localization", ({}))', main)
        self.assertIn("property var localization: ({})", map_view)
        self.assertIn("▲ LOCALIZATION LOST", map_view)
        self.assertIn("◐ LOCALIZATION WEAK", map_view)

    def test_navigation_popup_separates_targets_from_waypoint_routes(self):
        main = self.source("Main.qml")
        map_view = self.source("MapView.qml")
        self.assertIn("Math.min(app.width - 48, 1840)", main)
        self.assertIn('text: "2A · SINGLE TARGET"', map_view)
        self.assertIn('text: "2B · MULTI-STOP WAYPOINT ROUTE"', map_view)
        self.assertIn('navigationMessage = "Target selected · press GO TO TARGET"', main)
        self.assertIn('request("/api/navigation/initial-pose"', main)

    def test_mode_popup_stays_open_after_service_actions(self):
        main = self.source("Main.qml")
        self.assertIn(
            'else app.serviceAction(modelData.id, canStart ? "start" : "stop")',
            main,
        )
        self.assertNotIn(
            'app.serviceAction(modelData.id, canStart ? "start" : "stop"); modeDetail.close()',
            main,
        )

    def test_service_start_buttons_show_immediate_busy_feedback(self):
        main = self.source("Main.qml")
        services = self.source("ServicesView.qml")
        row = self.source("ServiceRow.qml")
        self.assertIn('property string pendingServiceId: ""', main)
        self.assertIn('pendingServiceId = id', main)
        self.assertIn('"STARTING…"', main)
        self.assertIn('SequentialAnimation on opacity', main)
        self.assertIn('pendingServiceId: app.pendingServiceId', main)
        self.assertIn('busy: root.pendingServiceId === modelData.id', services)
        self.assertIn('property bool busy: false', row)
        self.assertIn('scale: down ? 0.95 : 1.0', row)

    def test_explore_popup_shows_live_camera_beside_map(self):
        main = self.source("Main.qml")
        map_view = self.source("MapView.qml")
        self.assertIn('text: "LIVE CAMERA"', main)
        self.assertIn('app.value("telemetry.camera", ({})', main)
        self.assertIn('/api/camera.jpg?v=', main)
        self.assertIn('visible: app.selectedModeTitle === "EXPLORE"', main)
        self.assertIn('showRobotPose: app.selectedModeTitle === "NAVIGATION" || app.selectedModeTitle === "EXPLORE"', main)
        self.assertIn('visible: root.showRobotPose && root.robotPose.available', map_view)
        self.assertIn('"● ROBOT TRACKED"', map_view)
        self.assertIn('showProjectedPaths: app.selectedModeTitle === "NAVIGATION" || app.selectedModeTitle === "EXPLORE"', main)
        self.assertIn('frontiers: app.value("telemetry.map.frontiers", [])', main)
        self.assertIn('model: root.showExploreOverlay ? root.frontiers : []', map_view)
        self.assertIn('text: "F"', map_view)
        self.assertIn('text: "G"', map_view)
        self.assertIn('text: "F FRONTIER"', map_view)
        self.assertIn('text: "— GLOBAL"', map_view)
        self.assertIn('Timer { interval: 500; running: exploreCamera.visible', main)
        self.assertIn('app.value("telemetry.explore", ({})', main)
        self.assertIn('text: "AREA  "', main)
        self.assertIn('text: "GOALS  "', main)
        self.assertIn('text: "FRONTIERS  "', main)
        self.assertIn('function saveAndStopExplore()', main)
        self.assertIn('request("/api/explore/save-stop"', main)
        self.assertIn('"■ SAVE & STOP"', main)
        self.assertIn('function resumeExplore(mode)', main)
        self.assertIn('request("/api/explore/resume"', main)
        self.assertIn('"▶ RESUME SAVED"', main)
        self.assertIn('"▶ RESUME AT START"', main)
        self.assertIn('"CONFIRM RESUME"', main)

    def test_status_and_digital_twin_use_live_telemetry(self):
        status = self.source("StatusView.qml")
        twin = self.source("DigitalTwin.qml")
        self.assertIn("DigitalTwin", status)
        self.assertIn('jointValues: root.value("telemetry.joints.values"', status)
        self.assertIn('endEffector: root.value("telemetry.end_effector"', status)
        self.assertIn('motion: root.value("telemetry.motion"', status)
        self.assertIn('"system.memory.percent"', status)
        self.assertIn('"system.disk_free_gb"', status)
        self.assertIn("M3ProfileTwin", twin)
        self.assertNotIn("ShaderEffect", twin)

    def test_digital_twin_uses_urdf_joint_chain_and_parked_pose(self):
        twin = self.source("DigitalTwin.qml")
        scene = self.source("M3ProfileTwin.qml")
        # The renderer should use the robot's named ROS joints instead of
        # assuming the publisher will always keep a particular array order.
        for joint in ("arm1_Joint", "arm2_Joint", "arm3_Joint", "arm4_Joint", "arm5_Joint", "rlink1_Joint"):
            self.assertIn(joint, scene)
        self.assertIn('property real j2: jointDegrees("arm2_Joint", 1, 135)', scene)
        self.assertIn('property real j3: jointDegrees("arm3_Joint", 2, 12)', scene)
        self.assertIn('property real j4: jointDegrees("arm4_Joint", 3, 20)', scene)
        self.assertIn('property real j5: jointDegrees("arm5_Joint", 4, 90)', scene)
        self.assertIn("M3ProfileTwin", twin)
        self.assertNotIn("Scene3D", scene)
        self.assertNotIn("Qt3D", scene)
        self.assertIn("hasEndEffector()", scene)
        self.assertIn("m3pro-chassis-photo-alpha.png", scene)
        self.assertIn("M3ArmLink", scene)
        self.assertIn("Each moving section is a child of its physical parent pivot", scene)
        self.assertNotIn("Camera.STL", scene)
        self.assertNotIn("arm_base_Link.STL", scene)
        self.assertIn("property real opening", scene)
        self.assertIn("Math.abs(twin.gripper)", scene)
        self.assertIn("m3pro-chassis-photo-alpha.png", scene)
        self.assertIn("RotationAnimation on wheelPhase", scene)
        self.assertIn("visible: twin.moving", scene)

    def test_status_uses_explicit_latest_images_action(self):
        status = self.source("StatusView.qml")
        self.assertIn('text: "LATEST IMAGES"', status)
        self.assertIn("onClicked: root.showActionVisuals = true", status)
        self.assertNotIn("onActivated: root.showActionVisuals = true", status)

    def test_qml_assets_and_module_manifest_exist(self):
        qmldir = (QML / "qmldir").read_text(encoding="utf-8")
        self.assertIn("MapView 1.0 MapView.qml", qmldir)
        for component in (
            "ConsolePanel", "DigitalTwin", "EyesFace", "HistoryChart",
            "LightDialog", "M3ArmLink", "M3ProfileLayer", "M3ProfileTwin", "MapProfilePanel", "MapView", "Metric", "ServiceRow", "ServicesView", "StatusView", "TrackingView",
        ):
            self.assertTrue((QML / f"{component}.qml").is_file(), component)
        for asset in (
            "crt-reference-overlay.png", "crt-screen-texture.png",
            "crt-button-power-awake.png", "crt-button-status-unpressed.png",
        ):
            path = ROOT / "assets" / asset
            self.assertTrue(path.is_file(), asset)
            self.assertEqual(b"\x89PNG\r\n\x1a\n", path.read_bytes()[:8], asset)

        model_dir = ROOT / "assets" / "m3pro-profile"
        manifest = model_dir / "manifest.json"
        self.assertTrue(manifest.is_file())
        model = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual("m3pro.urdf", model["source_urdf"])
        self.assertEqual(["Camera.STL", "arm_base_Link.STL"], model["excluded"])
        self.assertEqual("left_orthographic", model["projection"])
        self.assertEqual("m3pro-chassis-photo-alpha.png", model["fixed_body"])
        links = {visual["link"] for visual in model["visuals"]}
        self.assertEqual(13, len(links))
        for link in ("arm1", "arm2", "arm3", "arm4", "arm5", "Gripping", "camera_link", "rlink1", "rlink2", "rlink3", "llink1", "llink2", "llink3"):
            self.assertIn(link, links)
            self.assertTrue((model_dir / f"{link}.png").is_file(), link)
        self.assertTrue((model_dir / model["fixed_body"]).is_file())

    def test_profile_twin_has_no_qt3d_runtime_dependency(self):
        installer = (ROOT / "install-dashboard.sh").read_text(encoding="utf-8")
        audit = (ROOT / "verify-installation.sh").read_text(encoding="utf-8")
        self.assertNotIn("qt3d", installer.lower())
        self.assertNotIn("qt3d", audit.lower())

    def test_hiccups_can_be_started_by_holding_the_nose(self):
        eyes = self.source("ShaderEyes.qml")
        self.assertIn("onPressAndHold: { held = true; if (!eyes.markInteraction()) eyes.startHiccups() }", eyes)
        self.assertIn('eyes.post("/api/face/hiccup-jolt")', eyes)
        self.assertIn("Timer { id: hiccupAutoStop; interval: 20000", eyes)
        self.assertIn("eyes.shaderTime - eyes.lastInteractionAt <= 80", eyes)
        self.assertIn('if (voiceState === "listening")', eyes)

    def test_snoring_is_bounded_and_requires_playful_interaction(self):
        eyes = self.source("ShaderEyes.qml")
        self.assertIn("property bool snoreArmed: false", eyes)
        self.assertIn("shaderTime - snoreIdleAt < 120", eyes)
        self.assertIn("function armSnore()", eyes)
        self.assertGreaterEqual(eyes.count("armSnore()"), 9)
        self.assertIn("running: eyes.snoreArmed", eyes)
        self.assertIn("Math.abs(linearSpeed) > .015", eyes)
        self.assertIn("navigationActive", eyes)
        self.assertIn("snoredSinceInteraction", eyes)
        self.assertIn("Timer { id: snoreEnd; interval: 30000; onTriggered: eyes.finishSnoring() }", eyes)
        self.assertIn('eyes.post("/api/face/snore")', eyes)
        self.assertIn("powerPressed = true", eyes)
        self.assertIn('post("/api/face/wake")', eyes)
        self.assertIn('post("/api/face/wake-motion")', eyes)

    def test_tracking_view_never_changes_the_open_page(self):
        main = self.source("Main.qml")
        status = self.source("StatusView.qml")
        tracking = self.source("TrackingView.qml")
        kiosk = (ROOT / "qml-kiosk.sh").read_text(encoding="utf-8")
        self.assertIn("TrackingView", status)
        self.assertIn("visible: root.trackingActive()", status)
        self.assertIn("api/tracking.jpg?v=", tracking)
        self.assertNotIn("tracking", main.lower())
        self.assertNotIn("xset s off -dpms", kiosk)

    def test_standby_wakes_on_any_touch_and_reuses_the_sleeping_eyes(self):
        main = self.source("Main.qml")
        self.assertIn("property bool standingBy: false", main)
        self.assertIn("property bool wakingUp: false", main)
        self.assertIn('mood: (app.eyesSleeping || app.standingBy) ? "sleeping" : app.eyeMood', main)
        self.assertIn("function registerTouchActivity()", main)
        self.assertIn('request("/api/activity/touch", "POST"', main)
        self.assertIn("if (standingBy) wakeFromStandby()", main)
        self.assertIn('request("/api/standby/exit", "POST"', main)
        self.assertIn("propagateComposedEvents: true", main)
        self.assertIn("app.registerTouchActivity(); mouse.accepted = false", main)
        self.assertIn('text: "WAKING UP…"', main)

    def test_standby_never_fires_mid_task_and_button_lives_in_services(self):
        main = self.source("Main.qml")
        services = self.source("ServicesView.qml")
        self.assertIn("function enterStandby()", main)
        self.assertIn('request("/api/standby/enter", "POST"', main)
        self.assertIn("function pollStandby()", main)
        self.assertIn('request("/api/standby", "GET"', main)
        self.assertIn("signal enterStandby()", services)
        self.assertIn("signal wakeFromStandby()", services)
        self.assertIn('root.standingBy ? "☼  WAKE UP" : "☾  STANDBY"', services)
        self.assertIn("onClicked: root.standingBy ? root.wakeFromStandby() : root.enterStandby()", services)

    def test_standby_idle_timeout_is_configurable_in_its_own_dialog(self):
        main = self.source("Main.qml")
        services = self.source("ServicesView.qml")
        dialog = self.source("StandbyDialog.qml")
        self.assertIn("function setStandbyIdleMinutes(minutes)", main)
        self.assertIn('request("/api/standby/config", "POST"', main)
        self.assertIn("StandbyDialog {", main)
        self.assertIn("signal openStandbySettings()", services)
        self.assertIn("onClicked: root.openStandbySettings()", services)
        self.assertIn("signal applyIdleMinutes(int minutes)", dialog)
        self.assertIn("Never triggers while the robot is actively navigating, exploring, or under manual control", dialog)

    def test_standby_surfaces_partial_errors_instead_of_a_silent_success(self):
        main = self.source("Main.qml")
        # A 200 OK response from /api/standby/enter or /exit can still carry
        # a non-empty "errors" array (e.g. one service failed to stop/start
        # while the rest succeeded) - this must reach the user, not be
        # silently treated as a clean success.
        self.assertIn("function summarizePartialErrors(data)", main)
        self.assertIn('"Standby, but with issues · "', main)
        self.assertIn('"Awake, but with issues · "', main)


if __name__ == "__main__":
    unittest.main()

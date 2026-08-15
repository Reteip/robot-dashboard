import re
import struct
import unittest
from html.parser import HTMLParser
from pathlib import Path

from PIL import Image, ImageChops


ROOT = Path(__file__).resolve().parents[1]


class DashboardParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.eye_sides = []
        self.nav_views = []

    def handle_starttag(self, _tag, attrs):
        values = dict(attrs)
        if "id" in values:
            self.ids.append(values["id"])
        if values.get("data-eye"):
            self.eye_sides.append(values["data-eye"])
        if values.get("data-view") and "nav-button" in values.get("class", ""):
            self.nav_views.append(values["data-view"])


class FrontendContractTests(unittest.TestCase):
    def test_qml_frontend_has_lightweight_crt_and_service_controls(self):
        qml = (ROOT / "qml" / "Main.qml").read_text(encoding="utf-8")
        self.assertIn('source: "../assets/crt-reference-overlay.png"', qml)
        self.assertIn("app.activePage !== 0", qml)
        self.assertIn('request("/api/history"', qml)
        self.assertTrue((ROOT / "qml" / "HistoryChart.qml").is_file())
        self.assertIn("RECENT OUTPUT", qml)
        self.assertIn("function openService", qml)
        self.assertTrue((ROOT / "qml" / "EyesFace.qml").is_file())
        self.assertNotIn("ShaderEffect", (ROOT / "qml" / "EyesFace.qml").read_text(encoding="utf-8"))
        self.assertIn("phosphorWash", qml)
        self.assertIn("scanSweep", qml)
        self.assertIn('sequence: "F2"', qml)
        self.assertIn('request("/api/eyes/open"', qml)
        self.assertTrue((ROOT / "qml" / "ShaderEyes.qml").is_file())
        self.assertIn("expressionHeight", (ROOT / "qml" / "ShaderEyes.qml").read_text(encoding="utf-8"))
        self.assertIn("model: 74", qml)
        self.assertIn("/api/services", qml)
        self.assertIn("/api/exit", qml)
        self.assertIn("Live robot telemetry", qml)
        self.assertIn('path.indexOf("/api/services/") === 0', qml)
        self.assertIn("serviceActionRequest ? 15000 : 4000", qml)
        self.assertIn('activity.state === "alert"', qml)
        self.assertIn('mood === "searching"', (ROOT / "qml" / "ShaderEyes.qml").read_text(encoding="utf-8"))
        self.assertIn('recentPinches >= 5', (ROOT / "qml" / "ShaderEyes.qml").read_text(encoding="utf-8"))
        self.assertNotIn("ShaderEffect", qml)

    def test_qml_status_and_services_reserve_space_for_live_controls(self):
        status = (ROOT / "qml" / "StatusView.qml").read_text(encoding="utf-8")
        services = (ROOT / "qml" / "ServicesView.qml").read_text(encoding="utf-8")
        self.assertIn('anchors.right: parent.right', status)
        self.assertIn('root.number("telemetry.battery.voltage", 0).toFixed(2) + " V"', status)
        self.assertIn('Layout.preferredHeight: 112', services)
        self.assertIn('Layout.preferredWidth: 210', services)
        self.assertNotIn('NETWORK MODES', services)
        self.assertNotIn('networkModeRequested', services)
        self.assertIn('manualControlIds: ["remote_control", "keyboard_control"]', services)
        self.assertIn('MANUAL CONTROL', services)
        self.assertIn('START GAMEPAD', services)
        self.assertIn('OPEN KEYBOARD', services)
        self.assertNotIn('Layout.preferredHeight: 142; title: "MANUAL CONTROL"', services)
        self.assertNotIn('/api/network/modes', (ROOT / "qml" / "Main.qml").read_text(encoding="utf-8"))

    def test_qml_services_expose_all_mode_choices_and_composite_children(self):
        services = (ROOT / "qml" / "ServicesView.qml").read_text(encoding="utf-8")
        main = (ROOT / "qml" / "Main.qml").read_text(encoding="utf-8")
        self.assertIn('mappingActionIds: ["save_map", "save_pose_graph", "save_pbstream"]', services)
        self.assertIn('root.openMode("MAPPING"', services)
        self.assertIn('root.openMode("NAVIGATION"', services)
        self.assertIn("id: modeDetail", main)
        self.assertIn("app.selectedService.children", main)
        self.assertIn("function serviceById", main)

    def test_qml_status_has_lightweight_telemetry_driven_m3pro_twin(self):
        status = (ROOT / "qml" / "StatusView.qml").read_text(encoding="utf-8")
        twin = (ROOT / "qml" / "DigitalTwin.qml").read_text(encoding="utf-8")
        self.assertIn('Layout.columnSpan: 3; Layout.rowSpan: 2', status)
        self.assertIn("DigitalTwin", status)
        self.assertIn('jointValues: root.value("telemetry.joints.values"', status)
        self.assertIn('endEffector: root.value("telemetry.end_effector"', status)
        self.assertIn('motion: root.value("telemetry.motion"', status)
        self.assertIn("m3pro.urdf", twin)
        self.assertIn("four-wheel base", twin)
        self.assertIn("forward touchscreen", twin)
        self.assertIn("visible cable loop", twin)
        self.assertNotIn("ShaderEffect", twin)

    def test_qml_cpu_panel_keeps_resource_metrics_with_the_cpu_readout(self):
        status = (ROOT / "qml" / "StatusView.qml").read_text(encoding="utf-8")
        self.assertIn('"system.memory.percent"', status)
        self.assertIn('"system.tegrastats.swap.used_mb"', status)
        self.assertIn('"system.disk_percent"', status)
        self.assertIn('"system.disk_free_gb"', status)

    def test_service_controls_have_mouse_pointer_affordances(self):
        source = (Path(__file__).resolve().parents[1] / "services.css").read_text(encoding="utf-8")
        self.assertIn('.dashboard[data-view="services"] button:not(:disabled)', source)
        self.assertIn('cursor:pointer', source)

    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "index.html").read_text(encoding="utf-8")
        cls.css = (ROOT / "eyes.css").read_text(encoding="utf-8")
        cls.app = (ROOT / "app.js").read_text(encoding="utf-8")
        cls.parser = DashboardParser()
        cls.parser.feed(cls.html)

    def test_html_ids_are_unique(self):
        self.assertEqual(len(self.parser.ids), len(set(self.parser.ids)))

    def test_all_literal_javascript_ids_exist(self):
        referenced = set(re.findall(r"\$\(['\"]([^'\"]+)['\"]\)", self.app))
        missing = sorted(referenced - set(self.parser.ids))
        self.assertEqual(missing, [], f"JavaScript references missing elements: {missing}")

    def test_three_touch_views_and_two_eye_targets(self):
        self.assertEqual(self.parser.nav_views, ["overview", "status", "services"])
        self.assertEqual(self.parser.eye_sides, ["left", "right"])
        self.assertIn("power-button", self.parser.ids)
        self.assertIn("[o_o]", self.html)
        self.assertIn("[|=|]", self.html)

    def test_service_detail_dialog_owns_state_color_variables(self):
        services = (ROOT / "services.css").read_text(encoding="utf-8")
        dialog_rule = re.search(r"\.service-detail-dialog\{([^}]+)\}", services)
        self.assertIsNotNone(dialog_rule)
        self.assertIn("--service-running", dialog_rule.group(1))
        self.assertIn("--service-degraded", dialog_rule.group(1))

    def test_recent_service_output_is_a_left_aligned_scrollable_terminal(self):
        services = (ROOT / "services.css").read_text(encoding="utf-8")
        log_rule = re.search(r"\.detail-output pre\{([^}]+)\}", services)
        self.assertIsNotNone(log_rule)
        self.assertIn("text-align:left", log_rule.group(1))
        self.assertIn("overflow:auto", log_rule.group(1))
        self.assertIn("white-space:pre-wrap", log_rule.group(1))

    def test_services_view_avoids_hidden_and_unchanged_repaints(self):
        self.assertIn("dataset.view === 'services') return", self.app)
        self.assertIn("let lastServiceRenderSignature = ''", self.app)
        self.assertIn("renderSignature !== lastServiceRenderSignature", self.app)
        self.assertIn("textContent !== output", self.app)
        self.assertIn("view === 'services' ? 30000", self.app)

    def test_eyes_overview_throttles_quiet_crt_repaints(self):
        eyes = (ROOT / "eyes.css").read_text(encoding="utf-8")
        self.assertIn("let lastOverviewRenderAt = 0", self.app)
        self.assertIn("now - lastOverviewRenderAt < 4000", self.app)
        self.assertIn("return active ? 900 : 5000", self.app)
        self.assertIn('data-eyes-idle="true"', eyes)

    def test_eye_pair_has_single_centering_authority(self):
        legacy = (ROOT / "styles.css").read_text(encoding="utf-8")
        combined = legacy + "\n" + self.css
        self.assertIn("justify-content:center", self.css)
        self.assertIn("gap:var(--eye-gap)", self.css)
        self.assertIn("flex:0 0 var(--eye-width)", self.css)
        self.assertIn("height:var(--eye-height)", self.css)
        self.assertNotRegex(combined, r"eye-slot:(?:first|last)-child")
        self.assertNotRegex(combined, r"eye-slot[^}]*\bleft:\s*\d")

    def test_gaze_is_on_slot_and_shape_is_on_eye(self):
        slot = re.search(r"\.dashboard\[data-view=\"overview\"\] \.eye-slot \{(.*?)\n\}", self.css, re.S)
        eye = re.search(r"\.dashboard\[data-view=\"overview\"\] \.robot-face\[data-expression\] \.eye \{(.*?)\n\}", self.css, re.S)
        self.assertIsNotNone(slot)
        self.assertIsNotNone(eye)
        self.assertIn("translate(var(--look-x),var(--look-y))", slot.group(1))
        self.assertIn("left:0", eye.group(1))
        self.assertIn("top:0", eye.group(1))
        self.assertIn("crt-eye-mask.png", eye.group(1))

    def test_every_runtime_expression_has_css(self):
        expressions = set(re.findall(r"showExpression\([^,]+,\s*['\"]([^'\"]+)", self.app))
        expressions.update(re.findall(r"\['([^']+)',\s*\d+\]", self.app))
        required = {"neutral", "blink-left", "blink-right"} | expressions
        missing = sorted(value for value in required if f'data-expression="{value}"' not in self.css)
        self.assertEqual(missing, [], f"Expressions without styling: {missing}")

    def test_glass_glow_and_reduced_motion_are_defined(self):
        self.assertIn("Ambient light is independent", self.css)
        self.assertIn("Glass highlight", self.css)
        self.assertIn("prefers-reduced-motion:reduce", self.css)
        self.assertIn("kr-voltage-sweep", self.css)
        self.assertIn("kr-eye-blink", self.css)
        self.assertNotIn("animation:kr-phosphor-breathe", self.css)
        self.assertNotIn("filter:blur(40px)", self.css)
        self.assertIn("mask:none", self.css)
        self.assertIn("avoiding hard glow cutoffs", self.css)

    def test_power_button_controls_eye_sleep(self):
        self.assertIn("setEyesSleeping", self.app)
        self.assertIn("setPowerSprite", self.app)
        self.assertIn("dataset.eyesPower", self.app)
        self.assertIn("eyesSleeping", self.app)
        self.assertIn("assets/crt-button-power-awake.png", self.app)
        self.assertIn("assets/crt-button-power-sleep.png", self.app)
        self.assertIn("assets/crt-button-power-pressed.png", self.app)
        self.assertIn("Wake eyes", self.app)
        self.assertIn("Put eyes to sleep", self.app)

    def test_eyes_animate_smoothly_and_react_to_commands(self):
        self.assertIn('create_subscription(Twist, "/cmd_vel"', (ROOT / "telemetry.py").read_text(encoding="utf-8"))
        self.assertNotIn("requestAnimationFrame(animateEyes)", self.app)
        self.assertIn("function applyGaze", self.app)
        self.assertIn("transition:transform 460ms", self.css)
        self.assertIn("const overview = document.querySelector('.dashboard')?.dataset.view === 'overview';", self.app)
        self.assertIn("if (overview) {", self.app)
        self.assertIn(".crt-raster", self.css)
        self.assertIn(".crt-sweep", self.css)
        self.assertIn("Screen-space raster", self.css)
        self.assertNotIn("rasterOffset", self.app)
        self.assertNotIn("backgroundPosition =", self.app)
        self.assertNotIn("personality.crtRaster", self.app)
        self.assertIn("personality.eyesElement.style.setProperty('--look-x'", self.app)
        self.assertIn(".dashboard[data-view=\"overview\"] .crt-sweep", self.css)
        self.assertIn("display:none;", self.css)
        self.assertIn('class="crt-raster"', self.html)
        self.assertIn("gazeTargetX", self.app)
        self.assertIn("function scheduleTelemetryRefresh()", self.app)
        self.assertIn("window.setTimeout(scheduleTelemetryRefresh, telemetryRefreshDelay())", self.app)
        self.assertNotIn("setInterval(refreshTelemetry", self.app)
        self.assertIn("COMMAND RECEIVED", self.app)
        self.assertIn("WONDERING", self.app)
        self.assertIn("document.querySelectorAll('.eye-slot')", self.app)
        self.assertIn('aria-label="Blink left eye"', self.html)
        self.assertIn("beginEyePress", self.app)
        self.assertIn("endEyePress", self.app)
        self.assertIn("eye-slot.is-pressed .eye", self.css)
        self.assertNotIn("personality.eyePokes", self.app)
        self.assertIn("/robot_mood", (ROOT / "telemetry.py").read_text(encoding="utf-8"))
        self.assertIn('"collector_version": 8', (ROOT / "telemetry.py").read_text(encoding="utf-8"))
        self.assertIn('"collector_version":8', (ROOT / "launch-dashboard.sh").read_text(encoding="utf-8"))
        self.assertIn("commandedMood", self.app)
        self.assertIn('data-expression="tired"', self.css)
        self.assertIn('data-expression="angry"', self.css)

    def test_crt_treatment_is_overview_only(self):
        crt_selectors = [
            selector.strip()
            for selector in re.findall(r"([^{}]+)\{", self.css)
            if "crt-display-effects" in selector or "crt-glass-bulge" in selector
        ]
        self.assertTrue(crt_selectors)
        for selector in crt_selectors:
            if selector == ".crt-display-effects,\n.crt-glass-bulge":
                continue
            self.assertIn('data-view="overview"', selector)
        self.assertNotIn('data-view="status"] .crt', self.css)
        self.assertRegex(self.css, r"\.crt-display-effects,\s*\n\.crt-glass-bulge\s*\{[^}]*display:none")
        self.assertRegex(self.css, r"\.dashboard\[data-view=\"overview\"\] \.touch-nav\s*\{[^}]*z-index:10000")
        self.assertRegex(self.css, r"\.dashboard\[data-view=\"overview\"\] \.touch-nav\s*\{[^}]*background:transparent")
        self.assertNotRegex(self.css, r"\.dashboard\[data-view=\"overview\"\] \.nav-button\[data-view=\"status\"\]:active\s*\{[^}]*transform")
        self.assertNotIn(".crt-power:active", self.css)

    def test_animated_crt_layers_are_above_glass_and_cheap_to_composite(self):
        glass = self.html.index('class="crt-glass-bulge"')
        raster = self.html.index('class="crt-raster"')
        sweep = self.html.index('class="crt-sweep"')
        self.assertLess(glass, raster)
        self.assertLess(raster, sweep)
        raster_marker = '.dashboard[data-view="overview"] .crt-raster {\n  z-index:10000;'
        sweep_marker = '.dashboard[data-view="overview"] .crt-sweep {\n  z-index:10000;'
        raster_start = self.css.index(raster_marker)
        sweep_start = self.css.index(sweep_marker)
        raster_rule = self.css[raster_start:self.css.index("}", raster_start)]
        sweep_rule = self.css[sweep_start:self.css.index("}", sweep_start)]
        for rule in (raster_rule, sweep_rule):
            self.assertIn("z-index:10000", rule)
            self.assertNotIn("mix-blend-mode", rule)
            self.assertNotIn("filter:", rule)
        self.assertNotIn("will-change", raster_rule)
        self.assertIn("display:none", sweep_rule)

    def test_crt_controls_are_sprite_images_not_painted_hit_areas(self):
        self.assertIn("crt-control-sprites", self.html)
        self.assertIn("crt-power-sprite", self.parser.ids)
        self.assertIn("crt-eyes-sprite", self.parser.ids)
        self.assertIn("crt-status-sprite", self.parser.ids)
        self.assertIn("battery-knob", self.parser.ids)
        self.assertIn("crt-hit-area crt-power-hit", self.html)
        self.assertRegex(self.css, r"\.dashboard\[data-view=\"overview\"\] \.crt-control-sprites\s*\{[^}]*pointer-events:none")
        self.assertRegex(self.css, r"\.dashboard\[data-view=\"overview\"\] \.crt-hit-area\s*\{[^}]*background:transparent")
        self.assertIn('rel="preload" as="image" href="assets/crt-button-status-pressed.png?v=dashboard-1.4.50"', self.html)
        self.assertIn('rel="preload" as="image" href="assets/crt-battery-knob.png?v=dashboard-1.4.50"', self.html)
        self.assertIn('rel="preload" as="image" href="assets/crt-eye-mask.png?v=dashboard-1.4.50"', self.html)
        self.assertIn("--crt-power-x:9.21875vw", self.css)
        self.assertIn("--crt-status-w:15.2083333vw", self.css)
        self.assertIn("contain:layout paint size style", self.css)
        self.assertIn("transform:translateZ(0) rotate(var(--battery-angle,0deg))", self.css)
        self.assertIn("clip-path:inset(3% 1% 1% 1% round 16%)", self.css)
        self.assertIn("clip-path:inset(3% 1% 3% 0% round 10%)", self.css)
        self.assertRegex(
            self.css,
            r"\.dashboard\[data-view=\"overview\"\] \.nav-button\[data-view=\"status\"\]\s*\{[^}]*background:transparent",
        )
        self.assertNotRegex(self.css, r"\.crt-power[^{}]*\{[^}]*crt-button")
        self.assertNotRegex(self.css, r"\.crt-knob[^{}]*\{[^}]*battery-knob")
        self.assertNotRegex(self.css, r"\.nav-button\[data-view=\"status\"\][^{}]*\{[^}]*crt-button")

    def test_crt_reference_overlay_asset_exists(self):
        overlay = ROOT / "assets" / "crt-reference-overlay.png"
        texture = ROOT / "assets" / "crt-screen-texture.png"
        mask = ROOT / "assets" / "crt-eye-mask.png"
        preview = ROOT / "assets" / "crt-preview.png"
        self.assertTrue(overlay.exists())
        self.assertTrue(texture.exists())
        self.assertTrue(mask.exists())
        self.assertTrue(preview.exists())
        self.assertIn("assets/crt-reference-overlay.png", self.css)
        self.assertIn("assets/crt-screen-texture.png", self.css)
        self.assertIn("assets/crt-eye-mask.png", self.css)
        sprite_sources = self.html + "\n" + self.app
        self.assertIn("assets/crt-button-eyes-unpressed.png", sprite_sources)
        self.assertIn("assets/crt-button-eyes-pressed.png", sprite_sources)
        self.assertIn("assets/crt-button-status-unpressed.png", sprite_sources)
        self.assertIn("assets/crt-button-status-pressed.png", sprite_sources)
        self.assertIn("assets/crt-button-power-awake.png", sprite_sources)
        self.assertIn("assets/crt-button-power-sleep.png", sprite_sources)
        self.assertIn("assets/crt-button-power-pressed.png", sprite_sources)
        self.assertIn("assets/crt-battery-knob.png", sprite_sources)
        self.assertNotIn("assets/battery-knob/battery-000.png", sprite_sources)
        self.assertIn("assets/crt-button-eyes-unpressed.png?v=dashboard-1.4.50", self.html)
        self.assertIn("assets/crt-battery-knob.png?v=dashboard-1.4.50", self.html)
        self.assertIn("assets/crt-reference-overlay.png?v=dashboard-1.4.50", self.css)
        self.assertIn('data-expression="wide"', self.css)
        self.assertIn('data-expression="curious-left"', self.css)
        self.assertIn("--crt-screen-left:4.2708333vw", self.css)
        self.assertIn("--crt-screen-bottom:23.4259259vh", self.css)
        button_assets = [
            ROOT / "assets" / "crt-button-eyes-unpressed.png",
            ROOT / "assets" / "crt-button-eyes-pressed.png",
            ROOT / "assets" / "crt-button-status-unpressed.png",
            ROOT / "assets" / "crt-button-status-pressed.png",
            ROOT / "assets" / "crt-button-power-awake.png",
            ROOT / "assets" / "crt-button-power-sleep.png",
            ROOT / "assets" / "crt-button-power-pressed.png",
            ROOT / "assets" / "crt-battery-knob.png",
        ]
        for asset in button_assets:
            self.assertTrue(asset.exists(), asset)
        asset_builder = (ROOT / "tools" / "build_crt_assets.py").read_text(encoding="utf-8")
        self.assertIn("SOURCE_DIR", asset_builder)
        self.assertIn("SOURCE_BUTTONS", asset_builder)
        self.assertIn("dim_blue", asset_builder)
        self.assertIn("save_battery_knob", asset_builder)
        self.assertNotIn("draw_baked_button_label", asset_builder)
        self.assertNotIn("erase_source_label", asset_builder)
        self.assertNotIn("draw_segmented_arc", asset_builder)
        self.assertNotIn("build_battery_dial_frame", asset_builder)
        self.assertEqual(self._png_info(overlay), (1920, 1080, 6))
        self.assertEqual(self._png_info(texture), (1754, 760, 6))
        self.assertEqual(self._png_info(mask), (128, 104, 0))
        self.assertEqual(self._png_info(preview), (1920, 1080, 6))
        self.assertEqual(self._png_info(ROOT / "assets" / "crt-button-eyes-unpressed.png"), (290, 98, 6))
        self.assertEqual(self._png_info(ROOT / "assets" / "crt-button-status-unpressed.png"), (292, 94, 6))
        self.assertEqual(self._png_info(ROOT / "assets" / "crt-button-power-awake.png"), (97, 79, 6))
        self.assertEqual(self._png_info(ROOT / "assets" / "crt-battery-knob.png"), (80, 67, 6))

    def test_battery_knob_is_single_rotating_sprite(self):
        knob = ROOT / "assets" / "crt-battery-knob.png"
        self.assertTrue(knob.exists())
        self.assertEqual(self._png_info(knob), (80, 67, 6))
        self.assertIn("assets/crt-battery-knob.png", self.app)
        self.assertIn("BATTERY_KNOB_REFERENCE_PERCENT = 20", self.app)
        self.assertIn("BATTERY_KNOB_SWEEP_DEGREES = 270", self.app)
        self.assertIn("--battery-angle", self.app)
        self.assertIn("batteryKnobRotation", self.app)
        self.assertNotIn("battery-${String(pct).padStart(3, '0')}.png", self.app)

    def test_crt_overlay_has_real_control_cutouts(self):
        overlay = Image.open(ROOT / "assets" / "crt-reference-overlay.png").convert("RGBA")
        button_boxes = {
            "power": (177, 898, 274, 977),
            "eyes": (346, 893, 636, 991),
            "status": (1257, 897, 1549, 991),
            "battery": (1664, 917, 1744, 984),
        }
        for name, box in button_boxes.items():
            alpha = overlay.crop(box).getchannel("A")
            minimum, maximum = alpha.getextrema()
            self.assertEqual(minimum, 0, name)
            self.assertGreater(maximum, 150, name)

        screen_alpha = overlay.crop((82, 67, 1836, 827)).getchannel("A")
        self.assertEqual(screen_alpha.getextrema()[0], 0)

    def test_power_sleep_sprite_only_mutes_lamp(self):
        awake = Image.open(ROOT / "assets" / "crt-button-power-awake.png").convert("RGBA")
        sleep = Image.open(ROOT / "assets" / "crt-button-power-sleep.png").convert("RGBA")
        self.assertEqual(awake.getchannel("A").tobytes(), sleep.getchannel("A").tobytes())
        diff = ImageChops.difference(awake, sleep).convert("L")
        changed = diff.point(lambda value: 255 if value > 18 else 0)
        bbox = changed.getbbox()
        self.assertIsNotNone(bbox)
        x1, y1, x2, y2 = bbox
        self.assertGreaterEqual(x1, 10)
        self.assertGreaterEqual(y1, 8)
        self.assertLessEqual(x2, 82)
        self.assertLessEqual(y2, 68)
        self.assertLess(sum(1 for value in changed.getdata() if value), 4000)

    def test_pressed_sprites_keep_shape_and_only_dim_blue(self):
        for normal_name, pressed_name in [
            ("crt-button-eyes-unpressed.png", "crt-button-eyes-pressed.png"),
            ("crt-button-status-unpressed.png", "crt-button-status-pressed.png"),
            ("crt-button-power-awake.png", "crt-button-power-pressed.png"),
        ]:
            normal = Image.open(ROOT / "assets" / normal_name).convert("RGBA")
            pressed = Image.open(ROOT / "assets" / pressed_name).convert("RGBA")
            self.assertEqual(normal.size, pressed.size)
            self.assertEqual(normal.getchannel("A").tobytes(), pressed.getchannel("A").tobytes())
            changed = 0
            for source, target in zip(normal.getdata(), pressed.getdata()):
                if source == target:
                    continue
                changed += 1
                self.assertGreater(source[2], source[0] + 10, pressed_name)
                self.assertLessEqual(target[0], source[0], pressed_name)
                self.assertLessEqual(target[1], source[1], pressed_name)
                self.assertLessEqual(target[2], source[2], pressed_name)
            self.assertGreater(changed, 0, pressed_name)

    def test_battery_display_keeps_last_known_value(self):
        self.assertIn("const ASSET_VERSION = 'dashboard-1.5.7'", self.app)
        self.assertIn("let lastBatteryPercent = null", self.app)
        self.assertIn("let lastBatteryVoltage = null", self.app)
        self.assertIn("Showing last battery estimate", self.app)
        self.assertIn("knob.style.setProperty('--battery-angle'", self.app)
        self.assertIn("preloadSpriteAssets", self.app)
        self.assertNotIn("setSpriteSource('battery-knob'", self.app)
        self.assertNotIn("style.backgroundImage", self.app)
        self.assertNotIn("setBatteryKnob(battery?.available ? battery.percent : 0)", self.app)
        self.assertIn("Last stored battery reading", self.app)
        self.assertIn("history.last_battery", self.app)

    def _png_info(self, path):
        data = path.read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(data[12:16], b"IHDR")
        width, height = struct.unpack(">II", data[16:24])
        color_type = data[25]
        return width, height, color_type

    def test_cache_version_is_consistent(self):
        version = "dashboard-1.5.7"
        files = ["index.html", "server.py", "kiosk.py", "launch-dashboard.sh"]
        for name in files:
            self.assertIn(version, (ROOT / name).read_text(encoding="utf-8"), name)

    def test_background_collector_service_is_defined(self):
        service = (ROOT / "robot-dashboard-collector.service").read_text(encoding="utf-8")
        runner = (ROOT / "run-background-collector.sh").read_text(encoding="utf-8")
        self.assertIn("WantedBy=default.target", service)
        self.assertIn("Restart=always", service)
        self.assertIn("telemetry.py", runner)
        self.assertIn("server.py", runner)
        self.assertIn("SAMPLER.start()", (ROOT / "server.py").read_text(encoding="utf-8"))

    def test_status_is_fixed_and_complete(self):
        status_ids = {
            "temperature", "cpu", "gpu", "memory", "disk", "jetson-power",
            "network-state", "network-interface", "network-link", "ip", "wifi-state",
            "wifi-ssid", "wifi-signal", "ros-state", "ros-nodes", "uptime",
            "joint-1", "joint-6", "pose-x", "pose-yaw", "linear-speed",
            "angular-speed", "battery-percent", "battery-voltage",
        }
        self.assertFalse(status_ids - set(self.parser.ids))
        styles = (ROOT / "styles.css").read_text(encoding="utf-8")
        self.assertIn('.dashboard[data-view="status"] .content-grid', styles)
        self.assertRegex(styles, r'data-view="status"[^}]*overflow:hidden')

    def test_live_cards_include_inline_history_charts(self):
        chart_ids = {"battery-chart", "cpu-chart", "gpu-chart", "temperature-chart", "power-chart"}
        self.assertFalse(chart_ids - set(self.parser.ids))
        self.assertIn("/api/history", self.app)
        self.assertIn("function renderHistoryChart", self.app)
        styles = (ROOT / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".inline-history-chart", styles)
        for chart_id in chart_ids:
            self.assertRegex(self.html, rf'class="inline-history-chart" id="{chart_id}"')

    def test_message_console_replaces_large_resource_and_software_cards(self):
        self.assertIn("messages-card", self.html)
        self.assertIn("message-list", self.parser.ids)
        self.assertIn("message-state", self.parser.ids)
        self.assertNotIn('class="card compact-card memory-card"', self.html)
        self.assertNotIn('class="card compact-card storage-card"', self.html)
        self.assertNotIn('class="card software"', self.html)
        self.assertNotIn('class="card runtime"', self.html)
        self.assertIn("resource-details", self.html)
        self.assertIn('create_subscription(Log, "/rosout"', (ROOT / "telemetry.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

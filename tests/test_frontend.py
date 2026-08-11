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

    def test_two_touch_views_and_two_eye_targets(self):
        self.assertEqual(self.parser.nav_views, ["overview", "status"])
        self.assertEqual(self.parser.eye_sides, ["left", "right"])
        self.assertIn("power-button", self.parser.ids)
        self.assertIn("[o_o]", self.html)
        self.assertIn("[|=|]", self.html)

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
        self.assertIn("kr-phosphor-breathe", self.css)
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

    def test_crt_controls_are_sprite_images_not_painted_hit_areas(self):
        self.assertIn("crt-control-sprites", self.html)
        self.assertIn("crt-power-sprite", self.parser.ids)
        self.assertIn("crt-eyes-sprite", self.parser.ids)
        self.assertIn("crt-status-sprite", self.parser.ids)
        self.assertIn("battery-knob", self.parser.ids)
        self.assertIn("crt-hit-area crt-power-hit", self.html)
        self.assertRegex(self.css, r"\.dashboard\[data-view=\"overview\"\] \.crt-control-sprites\s*\{[^}]*pointer-events:none")
        self.assertRegex(self.css, r"\.dashboard\[data-view=\"overview\"\] \.crt-hit-area\s*\{[^}]*background:transparent")
        self.assertIn('rel="preload" as="image" href="assets/crt-button-status-pressed.png?v=dashboard-1.4.31"', self.html)
        self.assertIn("--crt-power-x:8.8541667vw", self.css)
        self.assertIn("--crt-status-w:14.1145833vw", self.css)
        self.assertIn("contain:layout paint size style", self.css)
        self.assertIn("clip-path:inset(12% 11% 6% 13% round 14%)", self.css)
        self.assertIn("clip-path:inset(8% 1% 2% 1% round 18%)", self.css)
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
        self.assertIn("assets/battery-knob/battery-000.png", sprite_sources)
        self.assertIn("assets/crt-button-eyes-unpressed.png?v=dashboard-1.4.31", self.html)
        self.assertIn("assets/battery-knob/battery-000.png?v=dashboard-1.4.31", self.html)
        self.assertIn("assets/crt-reference-overlay.png?v=dashboard-1.4.31", self.css)
        self.assertIn('data-expression="wide"', self.css)
        self.assertIn('data-expression="curious-left"', self.css)
        self.assertIn("--crt-screen-left:5.156vw", self.css)
        self.assertIn("--crt-screen-bottom:20.556vh", self.css)
        button_assets = [
            ROOT / "assets" / "crt-button-eyes-unpressed.png",
            ROOT / "assets" / "crt-button-eyes-pressed.png",
            ROOT / "assets" / "crt-button-status-unpressed.png",
            ROOT / "assets" / "crt-button-status-pressed.png",
            ROOT / "assets" / "crt-button-power-awake.png",
            ROOT / "assets" / "crt-button-power-sleep.png",
            ROOT / "assets" / "crt-button-power-pressed.png",
            ROOT / "assets" / "battery-knob" / "battery-000.png",
            ROOT / "assets" / "battery-knob" / "battery-050.png",
            ROOT / "assets" / "battery-knob" / "battery-100.png",
        ]
        for asset in button_assets:
            self.assertTrue(asset.exists(), asset)
        asset_builder = (ROOT / "tools" / "build_crt_assets.py").read_text(encoding="utf-8")
        self.assertIn("POWER_BUTTON_BOX", asset_builder)
        self.assertIn("BATTERY_KNOB_BOX", asset_builder)
        self.assertIn("build_ascii_button_sprite", asset_builder)
        self.assertIn("build_power_button_sprite", asset_builder)
        self.assertIn("build_battery_dial_frame", asset_builder)
        self.assertNotIn("draw_baked_button_label", asset_builder)
        self.assertNotIn("erase_source_label", asset_builder)
        self.assertNotIn("draw_segmented_arc", asset_builder)
        self.assertEqual(self._png_info(overlay), (1920, 1080, 6))
        self.assertEqual(self._png_info(texture), (1722, 768, 6))
        self.assertEqual(self._png_info(mask), (128, 104, 0))
        self.assertEqual(self._png_info(preview), (1920, 1080, 6))
        self.assertEqual(self._png_info(ROOT / "assets" / "crt-button-eyes-unpressed.png"), (244, 85, 6))
        self.assertEqual(self._png_info(ROOT / "assets" / "crt-button-status-unpressed.png"), (271, 85, 6))
        self.assertEqual(self._png_info(ROOT / "assets" / "crt-button-power-awake.png"), (122, 115, 6))
        self.assertEqual(self._png_info(ROOT / "assets" / "battery-knob" / "battery-100.png"), (118, 118, 6))

    def test_battery_knob_has_all_level_frames(self):
        knob_dir = ROOT / "assets" / "battery-knob"
        frames = sorted(knob_dir.glob("battery-*.png"))
        self.assertEqual([path.name for path in frames], [f"battery-{percent:03d}.png" for percent in range(101)])
        for frame in frames:
            self.assertEqual(self._png_info(frame), (118, 118, 6), frame)
        empty = Image.open(knob_dir / "battery-000.png").convert("RGBA").tobytes()
        full = Image.open(knob_dir / "battery-100.png").convert("RGBA").tobytes()
        self.assertNotEqual(empty, full)
        empty_image = Image.open(knob_dir / "battery-000.png").convert("RGBA")
        full_image = Image.open(knob_dir / "battery-100.png").convert("RGBA")
        diff = ImageChops.difference(empty_image, full_image).convert("L")
        changed = diff.point(lambda value: 255 if value > 18 else 0)
        bbox = changed.getbbox()
        self.assertIsNotNone(bbox)
        x1, y1, x2, y2 = bbox
        self.assertGreaterEqual(x1, 35)
        self.assertGreaterEqual(y1, 30)
        self.assertLessEqual(x2, 82)
        self.assertLessEqual(y2, 82)
        self.assertLess(sum(1 for value in changed.getdata() if value), 650)

    def test_crt_overlay_has_real_control_cutouts(self):
        overlay = Image.open(ROOT / "assets" / "crt-reference-overlay.png").convert("RGBA")
        button_boxes = {
            "power": (170, 915, 292, 1030),
            "eyes": (386, 940, 630, 1025),
            "status": (1274, 940, 1545, 1025),
            "battery": (1632, 912, 1750, 1030),
        }
        for name, box in button_boxes.items():
            alpha = overlay.crop(box).getchannel("A")
            self.assertEqual(alpha.getextrema(), (0, 255), name)

        screen_alpha = overlay.crop((99, 90, 1821, 858)).getchannel("A")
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
        self.assertGreaterEqual(x1, 35)
        self.assertGreaterEqual(y1, 35)
        self.assertLessEqual(x2, 100)
        self.assertLessEqual(y2, 100)
        self.assertLess(sum(1 for value in changed.getdata() if value), 2200)

    def test_battery_display_keeps_last_known_value(self):
        self.assertIn("const ASSET_VERSION = 'dashboard-1.4.31'", self.app)
        self.assertIn("let lastBatteryPercent = null", self.app)
        self.assertIn("let lastBatteryVoltage = null", self.app)
        self.assertIn("Showing last battery estimate", self.app)
        self.assertIn("setSpriteSource('battery-knob'", self.app)
        self.assertIn("preloadSpriteAssets", self.app)
        self.assertIn("battery-${String(pct).padStart(3, '0')}.png", self.app)
        self.assertNotIn("style.backgroundImage", self.app)
        self.assertNotIn("setBatteryKnob(battery?.available ? battery.percent : 0)", self.app)

    def _png_info(self, path):
        data = path.read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(data[12:16], b"IHDR")
        width, height = struct.unpack(">II", data[16:24])
        color_type = data[25]
        return width, height, color_type

    def test_cache_version_is_consistent(self):
        version = "dashboard-1.4.31"
        files = ["index.html", "server.py", "kiosk.py", "launch-dashboard.sh"]
        for name in files:
            self.assertIn(version, (ROOT / name).read_text(encoding="utf-8"), name)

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


if __name__ == "__main__":
    unittest.main()
